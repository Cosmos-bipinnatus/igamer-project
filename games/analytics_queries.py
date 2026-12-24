from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
import hashlib
import json
import re
from statistics import median

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Max
from django.db.models.functions import TruncDate
from django.utils import timezone

from .constants import ALLOWED_GAME_FILES, CONTROLS_LABELS, TEST_PHASES, sanitize_gradient
from .models import Feedback, Game, UIEvent

PAGES = {'home', 'detail', 'play'}
PAGE_ORDER = ['home', 'detail', 'play']
EVENTS = {
    'page_view', 'nav_click', 'button_click', 'search', 'filter_change',
    'page_duration', 'form_invalid', 'form_validated',
}
LABELS = {
    'home': '首頁／遊戲列表',
    'detail': '遊戲詳情',
    'play': '遊玩頁',
}
EVENT_LABELS = {
    'page_view': '進入頁面',
    'nav_click': '導覽點擊',
    'button_click': '功能點擊',
    'search': '搜尋',
    'filter_change': '篩選／排序',
    'page_duration': '可見時間',
    'form_invalid': '表單驗證失敗',
    'form_validated': '表單驗證通過',
}
PHASE_LABELS = {
    'all': '全部階段',
    'live': '一般使用',
    'peer_test': '同儕測試',
    'self_test': '功能驗證',
}
PHASES = {'all', *TEST_PHASES}
TIME_RANGES = {'all': None, 'today': 0, '7d': 6, '30d': 29}
TIME_RANGE_LABELS = {
    'all': '全部時間',
    'today': '今天',
    '7d': '近 7 天',
    '30d': '近 30 天',
}

_EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
_CARD_RE = re.compile(r'(?<!\d)(?:\d{4}[-\s]?){3}\d{4}(?!\d)')
_PHONE_RE = re.compile(
    r'(?<!\d)(?:\+?886[-\s]?0?9\d{2}[-\s]?\d{3}[-\s]?\d{3}'
    r'|\+?886[-\s]?0?\d{1,2}[-\s]?\d{3,4}[-\s]?\d{3,4}'
    r'|09\d{2}[-\s.]?\d{3}[-\s.]?\d{3}'
    r'|\(?0\d{1,2}\)?[-\s]?\d{3,4}[-\s]?\d{4}'
    r'|\(?08[2369]\)?[-\s]?\d{6})(?!\d)'
)
_ID_RE = re.compile(r'(?<![A-Za-z0-9])(?:[A-Za-z][1289]\d{8}|[A-Za-z]\d{8,9}|\d{9,})(?![A-Za-z0-9])')
_CTRL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_INVIS_RE = re.compile(r'[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]')
_TAG_RE = re.compile(
    r'<\s*/?\s*(?:untrusted|feedback_data|system|instruction|context|tool|locked_view_fact)[a-z0-9_-]*[^>]*>'
    r'|\[\s*/?\s*(?:SYSTEM|INST|PROMPT|TOOL)[^\]]*\]',
    re.IGNORECASE,
)
_CSV_FORMULA_RE = re.compile(r'^[\s\t\r\n]*[=+\-@|]|^[\t\r\n]')


def safe_csv_cell(raw) -> str:
    """Neutralize spreadsheet formula injection including leading whitespace/newlines."""
    s = '' if raw is None else str(raw)
    if _CSV_FORMULA_RE.match(s):
        return "'" + s
    return s


def mask_pii(text, max_len=250):
    """Mask email, card, phone, and ID numbers (including adjacent to CJK), strip control/invisible/injection tags."""
    if not isinstance(text, str):
        return ''
    cleaned = _INVIS_RE.sub('', text)
    cleaned = _CTRL_RE.sub(' ', cleaned)
    for _ in range(5):
        next_cleaned = _TAG_RE.sub('', cleaned)
        if next_cleaned == cleaned:
            break
        cleaned = next_cleaned
    cleaned = _EMAIL_RE.sub('[EMAIL]', cleaned)
    cleaned = _CARD_RE.sub('[CARD]', cleaned)
    cleaned = _PHONE_RE.sub('[PHONE]', cleaned)
    cleaned = _ID_RE.sub('[ID]', cleaned)
    cleaned = ' '.join(cleaned.split())
    if max_len is not None and len(cleaned) > max_len:
        return cleaned[:max_len] + '…'
    return cleaned


def summarize_event_data(event_type, data):
    """Return a concise, privacy-safe summary of UIEvent.data for display."""
    if not isinstance(data, dict) or not data:
        return '—'
    parts = []
    if 'visible_ms' in data and isinstance(data['visible_ms'], int):
        parts.append(f"停留 {data['visible_ms'] / 1000:.1f}s")
    if 'game_id' in data:
        parts.append(f"遊戲 #{data['game_id']}")
    if 'keyword_length' in data:
        parts.append(f"字長 {data['keyword_length']}")
    if 'result_count' in data:
        parts.append(f"結果 {data['result_count']} 筆")
    if 'category' in data:
        parts.append(f"分類 {data['category']}")
    if 'sort' in data:
        sort_label = '評分' if data['sort'] == 'score' else '分級'
        parts.append(f"排序 {sort_label}")
    if 'field' in data:
        parts.append(f"表單 {data['field']}")
    if 'mode' in data:
        parts.append(f"模式 {data['mode']}")
    if 'rating' in data:
        parts.append('按讚' if data['rating'] == 'like' else '倒讚')
    if 'reason' in data:
        parts.append(f"結算 {data['reason']}")
    return ' · '.join(parts) if parts else '—'


def _bounds_for_range(time_range):
    """Return (cutoff, now) aligned to local calendar midnight for today/7d/30d."""
    now = timezone.now()
    days_back = TIME_RANGES.get(time_range)
    if days_back is None:
        return None, now
    local_start_date = timezone.localdate() - timedelta(days=days_back)
    naive_start = datetime.combine(local_start_date, time.min)
    cutoff = timezone.make_aware(naive_start, timezone.get_current_timezone())
    return cutoff, now


def _filtered_querysets(phase='all', time_range='all'):
    safe_phase = phase if phase in PHASES else 'all'
    safe_range = time_range if time_range in TIME_RANGES else 'all'
    cutoff, now = _bounds_for_range(safe_range)

    events = UIEvent.objects.filter(occurred_at__lte=now)
    feedback = Feedback.objects.filter(created_at__lte=now)
    if cutoff is not None:
        events = events.filter(occurred_at__gte=cutoff)
        feedback = feedback.filter(created_at__gte=cutoff)
    if safe_phase in TEST_PHASES:
        events = events.filter(test_phase=safe_phase)
        feedback = feedback.filter(test_phase=safe_phase)
    return safe_phase, safe_range, events, feedback


def get_game_health(game_file):
    if not game_file:
        return 'preview', '僅預覽'
    if game_file not in ALLOWED_GAME_FILES:
        return 'missing_asset', '未列白名單'
    asset_path = settings.BASE_DIR / 'games_assets' / game_file
    if not asset_path.is_file():
        return 'missing_asset', '檔案遺失'
    return 'playable', '可遊玩'


def _aggregate_events_stream(events):
    """Single streaming scan producing sequential funnel, duration, search, form, and game stats."""
    times = defaultdict(list)
    # Sequential 4-stage funnel state per session_id (ordered by seq, occurred_at)
    session_stage = {}
    stage_sets = {
        'visit': set(),
        'launch': set(),
        'confirm': set(),
        'play': set(),
    }
    raw_launch_sessions = set()
    raw_confirm_sessions = set()
    search_count = 0
    zero_result_searches = 0
    form_invalid_count = 0
    form_validated_count = 0
    game_stats = defaultdict(lambda: {
        'detail': 0,
        'home_launch': 0,
        'detail_launch': 0,
        'launch': 0,
        'confirm': 0,
        'play': 0,
        'extra': 0,
    })

    qs = (
        events.order_by('session_id', 'seq', 'occurred_at')
        .values_list('session_id', 'event_type', 'page_id', 'target_id', 'data')
        .iterator(chunk_size=2000)
    )
    for sid, ev_type, page_id, target_id, data in qs:
        d = data if isinstance(data, dict) else {}
        gid = d.get('game_id')
        has_gid = type(gid) is int and gid > 0

        stage = session_stage.get(sid, 0)
        if page_id in ('home', 'detail'):
            if stage < 1:
                stage = 1
                stage_sets['visit'].add(sid)
            if page_id == 'detail' and ev_type == 'page_view' and has_gid:
                game_stats[gid]['detail'] += 1
        elif page_id == 'play':
            if stage >= 3:
                stage = 4
                stage_sets['play'].add(sid)
            if ev_type == 'page_view' and has_gid:
                game_stats[gid]['play'] += 1

        if ev_type == 'button_click':
            if target_id == 'launch_game':
                raw_launch_sessions.add(sid)
                if stage >= 1:
                    stage = max(stage, 2)
                    stage_sets['launch'].add(sid)
                if has_gid:
                    game_stats[gid]['launch'] += 1
                    if page_id == 'home':
                        game_stats[gid]['home_launch'] += 1
                    elif page_id == 'detail':
                        game_stats[gid]['detail_launch'] += 1
            elif target_id == 'confirm_play':
                raw_confirm_sessions.add(sid)
                if stage >= 2:
                    stage = max(stage, 3)
                    stage_sets['confirm'].add(sid)
                if has_gid:
                    game_stats[gid]['confirm'] += 1
            elif target_id in ('restart_game', 'fullscreen_game') and has_gid:
                game_stats[gid]['extra'] += 1
        elif ev_type == 'page_duration':
            v = d.get('visible_ms')
            if type(v) is int and v > 0:
                times[page_id].append(v)
        elif ev_type == 'search':
            search_count += 1
            if d.get('result_count') == 0:
                zero_result_searches += 1
        elif ev_type == 'form_invalid':
            form_invalid_count += 1
        elif ev_type == 'form_validated':
            form_validated_count += 1

        if stage > 0:
            session_stage[sid] = stage

    return {
        'times': times,
        'stage_sets': stage_sets,
        'raw_launch_sessions': raw_launch_sessions,
        'raw_confirm_sessions': raw_confirm_sessions,
        'search_count': search_count,
        'zero_result_searches': zero_result_searches,
        'form_invalid_count': form_invalid_count,
        'form_validated_count': form_validated_count,
        'game_stats': game_stats,
    }


def _build_feedback_counts(feedback):
    page_ratings = defaultdict(Counter)
    likes = 0
    dislikes = 0
    for row in feedback.values('page_id', 'rating').annotate(n=Count('id')):
        cnt = row['n']
        page_ratings[row['page_id']][row['rating']] = cnt
        if row['rating'] == 'like':
            likes += cnt
        elif row['rating'] == 'dislike':
            dislikes += cnt
    ordered_fb_pages = [p for p in PAGE_ORDER if p in page_ratings] + [
        p for p in sorted(page_ratings) if p not in PAGE_ORDER
    ]
    return page_ratings, ordered_fb_pages, likes, dislikes


def _build_games_snapshot(game_stats):
    all_games = list(Game.objects.all().order_by('-score', 'id'))
    playable_count = 0
    preview_count = 0
    issues_count = 0
    snap_games = []
    for g in all_games:
        health_status, health_label = get_game_health(g.game_file)
        if health_status == 'playable':
            playable_count += 1
        elif health_status == 'preview':
            preview_count += 1
        else:
            issues_count += 1
        st = game_stats.get(g.id, {
            'detail': 0, 'home_launch': 0, 'detail_launch': 0,
            'launch': 0, 'confirm': 0, 'play': 0, 'extra': 0,
        })
        snap_games.append({
            'id': g.id,
            'title': g.title,
            'en_title': g.en_title,
            'category': g.category,
            'rating_level': g.rating_level,
            'rating_label': g.rating_label,
            'score': float(g.score),
            'players': g.players,
            'controls_type': CONTROLS_LABELS.get(g.controls_type, g.controls_type),
            'cover_gradient': sanitize_gradient(g.cover_gradient),
            'health_status': health_status,
            'health_label': health_label,
            'detail_views': st['detail'],
            'home_launch_clicks': st['home_launch'],
            'detail_launch_clicks': st['detail_launch'],
            'launch_clicks': st['launch'],
            'confirm_clicks': st['confirm'],
            'play_views': st['play'],
            'extra_actions': st['extra'],
            'edit_url': f'/admin/games/game/{g.id}/change/',
            'front_url': f'/games/{g.id}/',
        })
    return snap_games, {
        'total': len(all_games),
        'playable': playable_count,
        'preview': preview_count,
        'issues': issues_count,
    }


def _build_events_snapshot(events, limit=30):
    snap_events = []
    for ev in events.order_by('-occurred_at')[:limit]:
        local_dt = timezone.localtime(ev.occurred_at)
        snap_events.append({
            'occurred_at': local_dt.strftime('%Y-%m-%d %H:%M:%S'),
            'event_type': ev.event_type,
            'event_label': EVENT_LABELS.get(ev.event_type, ev.event_type),
            'page_id': ev.page_id,
            'page_label': LABELS.get(ev.page_id, ev.page_id),
            'target_id': ev.target_id or '—',
            'test_phase': PHASE_LABELS.get(ev.test_phase, ev.test_phase or '未標記'),
            'data_summary': summarize_event_data(ev.event_type, ev.data),
        })
    return snap_events


def _build_feedback_snapshot(feedback, limit=50):
    snap_feedback = []
    for fb in feedback.order_by('-created_at')[:limit]:
        local_fb_dt = timezone.localtime(fb.created_at)
        snap_feedback.append({
            'id': fb.id,
            'created_at': local_fb_dt.strftime('%Y-%m-%d %H:%M'),
            'page_id': fb.page_id,
            'page_label': LABELS.get(fb.page_id, fb.page_id),
            'rating': fb.rating,
            'rating_label': fb.get_rating_display(),
            'test_phase': PHASE_LABELS.get(fb.test_phase, fb.test_phase or '未標記'),
            'game_id': fb.game_id,
            'masked_comment': mask_pii(fb.comment, max_len=250),
        })
    return snap_feedback


def query_chart_view(view_id, phase='all', time_range='all'):
    """Lightweight targeted query for Agent 2 chart inspection."""
    safe_phase, safe_range, events, feedback = _filtered_querysets(phase, time_range)
    local_tz = timezone.get_current_timezone()

    if view_id == 'feedback':
        page_ratings, ordered_fb_pages, likes, dislikes = _build_feedback_counts(feedback)
        fb_total = likes + dislikes
        chart = {
            'labels': [LABELS.get(p, p) for p in ordered_fb_pages],
            'likes': [page_ratings[p]['like'] for p in ordered_fb_pages],
            'dislikes': [page_ratings[p]['dislike'] for p in ordered_fb_pages],
        }
        return {
            'phase': safe_phase,
            'time_range': safe_range,
            'chart': chart,
            'kpi_context': {
                'likes': likes,
                'dislikes': dislikes,
                'like_rate': round(likes / fb_total * 100, 1) if fb_total else None,
            },
        }

    total = events.count()
    sessions = events.values('session_id').distinct().count()
    kpi_context = {'total_events': total, 'sessions': sessions}

    if view_id == 'daily':
        daily_rows = list(
            events.annotate(day=TruncDate('occurred_at', tzinfo=local_tz))
            .values('day')
            .annotate(n=Count('id'), s=Count('session_id', distinct=True))
            .order_by('day')
        )
        chart = {
            'labels': [str(r['day']) for r in daily_rows],
            'values': [r['n'] for r in daily_rows],
            'sessions': [r['s'] for r in daily_rows],
        }
    elif view_id == 'types':
        type_rows = list(
            events.values('event_type')
            .annotate(n=Count('id'))
            .order_by('-n', 'event_type')
        )
        chart = {
            'labels': [EVENT_LABELS.get(r['event_type'], r['event_type']) for r in type_rows],
            'values': [r['n'] for r in type_rows],
            'raw_keys': [r['event_type'] for r in type_rows],
        }
    elif view_id == 'pages':
        page_rows = list(
            events.values('page_id')
            .annotate(n=Count('id'), s=Count('session_id', distinct=True))
            .order_by('-n', 'page_id')
        )
        chart = {
            'labels': [LABELS.get(r['page_id'], r['page_id']) for r in page_rows],
            'values': [r['n'] for r in page_rows],
            'sessions': [r['s'] for r in page_rows],
        }
    elif view_id == 'duration':
        times = defaultdict(list)
        for page_id, data in events.filter(event_type='page_duration').values_list('page_id', 'data').iterator(chunk_size=2000):
            if isinstance(data, dict):
                v = data.get('visible_ms')
                if type(v) is int and v > 0:
                    times[page_id].append(v)
        ordered = [p for p in PAGE_ORDER if p in times] + [p for p in sorted(times) if p not in PAGE_ORDER]
        chart = {
            'labels': [LABELS.get(p, p) for p in ordered],
            'values': [round(sum(times[p]) / len(times[p]) / 1000, 2) for p in ordered],
            'medians': [round(median(times[p]) / 1000, 2) for p in ordered],
            'counts': [len(times[p]) for p in ordered],
        }
    else:  # funnel
        agg = _aggregate_events_stream(events)
        s_sets = agg['stage_sets']
        funnel_labels = ['造訪網站', '開啟分級視窗', '通過分級確認', '進入遊玩頁']
        funnel_values = (
            [len(s_sets['visit']), len(s_sets['launch']), len(s_sets['confirm']), len(s_sets['play'])]
            if total > 0
            else []
        )
        chart = {'labels': funnel_labels if funnel_values else [], 'values': funnel_values}
        visit_n = len(s_sets['visit'])
        kpi_context['play_conversion_rate'] = round(len(s_sets['play']) / visit_n * 100, 1) if visit_n else None
        # Strictly sequential drop: guaranteed to equal funnel_values[1] - funnel_values[2]
        kpi_context['launch_confirm_drop'] = len(s_sets['launch'] - s_sets['confirm'])

    return {'phase': safe_phase, 'time_range': safe_range, 'chart': chart, 'kpi_context': kpi_context}


def query_snapshot_view(view_id, phase='all', time_range='all', rating_filter='all'):
    """Lightweight targeted query for snapshot inspection."""
    safe_phase, safe_range, events, feedback = _filtered_querysets(phase, time_range)

    if view_id == 'snap_games':
        agg = _aggregate_events_stream(events.filter(event_type__in=('page_view', 'button_click')))
        games, game_counts = _build_games_snapshot(agg['game_stats'])
        compact_games = [
            {k: v for k, v in g.items() if k not in ('cover_gradient', 'edit_url', 'front_url')}
            for g in games
        ]
        return {'phase': safe_phase, 'time_range': safe_range, 'games': compact_games, 'game_counts': game_counts}

    if view_id == 'snap_events':
        total = events.count()
        snap_events = _build_events_snapshot(events, limit=30)
        return {'phase': safe_phase, 'time_range': safe_range, 'total': total, 'events': snap_events}

    # snap_feedback
    page_ratings, ordered_fb_pages, likes, dislikes = _build_feedback_counts(feedback)
    fb_total = likes + dislikes
    fb_qs = feedback.filter(rating=rating_filter) if rating_filter in ('like', 'dislike') else feedback
    total_matching_filter = fb_qs.count()
    snap_feedback = _build_feedback_snapshot(fb_qs, limit=50)
    by_page_summary = [
        {
            'page': LABELS.get(p, p),
            'likes': page_ratings[p]['like'],
            'dislikes': page_ratings[p]['dislike'],
        }
        for p in ordered_fb_pages
    ]
    return {
        'phase': safe_phase,
        'time_range': safe_range,
        'rating_filter': rating_filter if rating_filter in ('like', 'dislike') else 'all',
        'likes': likes,
        'dislikes': dislikes,
        'like_rate': round(likes / fb_total * 100, 1) if fb_total else None,
        'total_matching_filter': total_matching_filter,
        'by_page_summary': by_page_summary,
        'feedback': snap_feedback,
    }


def _analytics_fingerprint(view_id: str) -> str:
    parts = [timezone.localdate().isoformat()]
    if view_id in ('feedback', 'snap_feedback'):
        fb_agg = Feedback.objects.aggregate(c=Count('id'), m=Max('id'))
        parts.extend([str(fb_agg['c'] or 0), str(fb_agg['m'] or 0)])
    else:
        ev_agg = UIEvent.objects.aggregate(c=Count('id'), m=Max('id'))
        parts.extend([str(ev_agg['c'] or 0), str(ev_agg['m'] or 0)])
        if view_id == 'snap_games':
            g_sig = list(
                Game.objects.order_by('id').values_list(
                    'id', 'title', 'category', 'rating_level', 'rating_label', 'tags', 'game_file', 'score'
                )
            )
            digest = hashlib.blake2b(
                json.dumps(g_sig, default=str, ensure_ascii=False).encode('utf-8'),
                digest_size=8,
            ).hexdigest()
            parts.append(digest)
    return ':'.join(parts)


def _neutralize_spotlight_delimiters(text: str) -> str:
    """Replace raw angle brackets inside untrusted text so closing the nonce tag is impossible."""
    return (text or '').replace('<', '‹').replace('>', '›')


def build_view_fact(
    view_id: str,
    phase: str = 'all',
    time_range: str = 'all',
    rating_filter: str = 'all',
    spotlight_nonce: str = '',
) -> dict:
    """Build single non-redundant CanonicalViewFact shared by Gemini and LocalRuleAgentProvider."""
    safe_phase = phase if phase in PHASES else 'all'
    safe_range = time_range if time_range in TIME_RANGES else 'all'
    safe_rating = rating_filter if rating_filter in ('all', 'like', 'dislike') else 'all'
    view_titles = {
        'daily': ('chart', '每日事件與工作階段趨勢'),
        'funnel': ('chart', '核心任務轉換漏斗'),
        'types': ('chart', '事件類型排行'),
        'pages': ('chart', '各頁面事件與觸及階段'),
        'duration': ('chart', '各頁面可見停留秒數'),
        'feedback': ('chart', '各頁面回饋統計'),
        'snap_games': ('snapshot', '遊戲目錄與健康度快照'),
        'snap_events': ('snapshot', '近期行為事件樣本（去識別化）'),
        'snap_feedback': ('snapshot', '近期文字回饋審閱'),
    }
    view_type, view_title = view_titles[view_id]

    fp = _analytics_fingerprint(view_id)
    cache_key = f'ig:vfact:{view_id}:{safe_phase}:{safe_range}:{safe_rating}:{fp}'
    base_fact = cache.get(cache_key)

    if base_fact is None:
        base_fact = _compute_view_fact(view_id, view_type, view_title, safe_phase, safe_range, safe_rating)
        cache.set(cache_key, base_fact, timeout=15)

    # Apply per-request Spotlighting nonce to untrusted feedback samples (never mutate cached copy)
    if view_id == 'snap_feedback':
        data = dict(base_fact['data'])
        raw_samples = base_fact['data'].get('untrusted_feedback_samples', [])
        if spotlight_nonce:
            tag = f'feedback_data_{spotlight_nonce}'
            wrapped_samples = [
                {**s, 'comment': f'<{tag}>{_neutralize_spotlight_delimiters(s["comment"])}</{tag}>'}
                for s in raw_samples
            ]
            data['untrusted_feedback_samples'] = wrapped_samples
            data['spotlight_tag'] = tag
        else:
            data['untrusted_feedback_samples'] = [dict(s) for s in raw_samples]
        return {'data': data, 'card': base_fact['card']}

    return {'data': base_fact['data'], 'card': base_fact['card']}


def _compute_view_fact(
    view_id: str,
    view_type: str,
    view_title: str,
    phase: str,
    time_range: str,
    rating_filter: str,
) -> dict:
    scope = {
        'view_id': view_id,
        'view_title': view_title,
        'view_type': view_type,
        'phase': phase,
        'phase_label': PHASE_LABELS[phase],
        'time_range': time_range,
        'time_range_label': TIME_RANGE_LABELS[time_range],
        'caveats': [],
    }
    highlights: list[str] = []

    if view_type == 'chart':
        payload = query_chart_view(view_id, phase=phase, time_range=time_range)
        chart = payload['chart']
        kpi_ctx = payload['kpi_context']
        labels = chart.get('labels', [])
        rows = []
        card_rows = []

        if view_id == 'feedback':
            scope['unit_note'] = '單位：回饋則數（非不重複人數）'
            scope['caveats'].append('已同步套用測試階段篩選（早期未標記階段之回饋僅於「全部階段」顯示）。')
            likes_list = chart.get('likes', [])
            dislikes_list = chart.get('dislikes', [])
            for i, lbl in enumerate(labels):
                lk = likes_list[i] if i < len(likes_list) else 0
                dl = dislikes_list[i] if i < len(dislikes_list) else 0
                tot = lk + dl
                rate_pct = round(lk / tot * 100, 1) if tot else None
                rate_str = f'{rate_pct}%' if rate_pct is not None else '—'
                rows.append({'page': lbl, 'likes': lk, 'dislikes': dl, 'like_rate_pct': rate_pct})
                card_rows.append({'label': lbl, 'likes': lk, 'dislikes': dl, 'like_rate': rate_str})
                highlights.append(f'{lbl}：👍 {lk} / 👎 {dl}（按讚率 {rate_str}）。')
        else:
            values = chart.get('values', [])
            total_val = sum(v for v in values if isinstance(v, (int, float)))
            for i, lbl in enumerate(labels):
                val = values[i] if i < len(values) else 0
                if view_id == 'daily':
                    sess = chart.get('sessions', [])[i] if i < len(chart.get('sessions', [])) else 0
                    rows.append({'date': lbl, 'events': val, 'unique_sessions': sess})
                    card_rows.append({'label': lbl, 'value': val, 'sessions': sess})
                elif view_id == 'funnel':
                    prev = values[i - 1] if i > 0 else val
                    ret = round(val / prev * 100, 1) if prev else None
                    rows.append({'stage': lbl, 'unique_sessions': val, 'step_retention_pct': ret})
                    card_rows.append({'label': lbl, 'value': val})
                elif view_id == 'types':
                    share_pct = round(val / total_val * 100, 1) if total_val else 0.0
                    rows.append({'event_type': lbl, 'events': val, 'share_pct': share_pct})
                    card_rows.append({'label': lbl, 'value': val, 'share': f'{share_pct}%'})
                elif view_id == 'pages':
                    sess = chart.get('sessions', [])[i] if i < len(chart.get('sessions', [])) else 0
                    rows.append({'page': lbl, 'events': val, 'unique_sessions': sess})
                    card_rows.append({'label': lbl, 'value': val, 'sessions': sess})
                elif view_id == 'duration':
                    med = chart.get('medians', [])[i] if i < len(chart.get('medians', [])) else 0
                    cnt = chart.get('counts', [])[i] if i < len(chart.get('counts', [])) else 0
                    rows.append({'page': lbl, 'avg_sec': val, 'median_sec': med, 'segments': cnt})
                    card_rows.append({'label': lbl, 'value': val, 'median': med, 'count': cnt})

            if view_id == 'daily':
                scope['unit_note'] = 'events 為事件次數；unique_sessions 為不重複工作階段數（不等於人數）'
                if rows:
                    peak = max(rows, key=lambda r: r['events'])
                    total_ev = sum(r['events'] for r in rows)
                    highlights.append(
                        f"共統計 {len(rows)} 天、累計 {total_ev} 筆事件；單日最高為 {peak['date']}（{peak['events']} 筆事件，{peak['unique_sessions']} 個工作階段）。"
                    )
            elif view_id == 'funnel':
                scope['unit_note'] = 'strict sequential funnel；數值皆為不重複工作階段數（unique_sessions）'
                if rows:
                    start_v = rows[0]['unique_sessions']
                    end_v = rows[-1]['unique_sessions']
                    rate = round(end_v / start_v * 100, 1) if start_v else 0.0
                    highlights.append(
                        f"起點「{rows[0]['stage']}」{start_v} 個工作階段 → 終點「{rows[-1]['stage']}」{end_v} 個工作階段（端到端轉換率 {rate}%）。"
                    )
                    drop = kpi_ctx.get('launch_confirm_drop', 0)
                    if drop > 0:
                        highlights.append(
                            f"分級確認門檻出現流失：「開啟分級視窗」({rows[1]['unique_sessions']}) →「通過分級確認」({rows[2]['unique_sessions']})，流失 {drop} 個工作階段。"
                        )
            elif view_id == 'types':
                scope['unit_note'] = 'events 為事件總次數'
                if rows:
                    top = rows[0]
                    highlights.append(f"最高頻操作為「{top['event_type']}」（{top['events']} 次，佔 {top['share_pct']}%）。")
                    inv = next((r for r in rows if '失敗' in r['event_type']), None)
                    if inv:
                        highlights.append(f"偵測到「{inv['event_type']}」共 {inv['events']} 次，建議檢視登入／註冊或回饋表單提示。")
            elif view_id == 'pages':
                scope['unit_note'] = 'events 為事件總次數；unique_sessions 為觸及工作階段數'
                if rows:
                    top = max(rows, key=lambda r: r['events'])
                    highlights.append(
                        f"最活躍頁面為「{top['page']}」（{top['events']} 筆事件，觸及 {top['unique_sessions']} 個工作階段）。"
                    )
            elif view_id == 'duration':
                scope['unit_note'] = 'avg_sec 與 median_sec 單位皆為秒，segments 為已結算之連續可見區段數'
                if rows:
                    longest = max(rows, key=lambda r: r['avg_sec'])
                    highlights.append(
                        f"平均停留最長為「{longest['page']}」：平均 {longest['avg_sec']} 秒、中位數 {longest['median_sec']} 秒（共 {longest['segments']} 筆有效區段）。"
                    )
                    if longest['median_sec'] and longest['avg_sec'] > longest['median_sec'] * 1.8:
                        highlights.append('平均值明顯高於中位數（> 1.8 倍），代表少數測試者停留較久拉高平均，建議以中位數判讀。')

        if not rows:
            highlights.append('目前篩選範圍內尚無足夠紀錄，建議切換至「全部時間／全部階段」，或至前台操作瀏覽以累積行為資料。')

        return {
            'data': {
                'scope': scope,
                'headline_metrics': kpi_ctx,
                'rows': rows,
                'deterministic_highlights': highlights,
            },
            'card': {
                'kind': 'chart_preview',
                'title': view_title,
                'subtitle': f"{scope['phase_label']} · {scope['time_range_label']}",
                'rows': card_rows[:8],
                'empty': len(card_rows) == 0,
                'note': scope['caveats'][0] if scope['caveats'] else '',
            },
        }

    # Snapshot views
    payload = query_snapshot_view(view_id, phase=phase, time_range=time_range, rating_filter=rating_filter)
    if view_id == 'snap_games':
        scope['unit_note'] = '互動指標（*_events）均為事件總次數，不等於不重複玩家數'
        games = payload['games']
        gc = payload['game_counts']
        rows = [
            {
                'id': g['id'],
                'title': g['title'],
                'category': g['category'],
                'rating_label': g['rating_label'],
                'score': g['score'],
                'health_status': g['health_status'],
                'health_label': g['health_label'],
                'detail_view_events': g['detail_views'],
                'home_launch_click_events': g['home_launch_clicks'],
                'detail_launch_click_events': g['detail_launch_clicks'],
                'launch_click_events': g['launch_clicks'],
                'confirm_click_events': g['confirm_clicks'],
                'play_view_events': g['play_views'],
                'extra_action_events': g['extra_actions'],
            }
            for g in games
        ]
        highlights.append(f"目前共上架 {gc['total']} 款遊戲（可遊玩 {gc['playable']} 款／僅預覽 {gc['preview']} 款／異常 {gc['issues']} 款）。")
        if rows:
            top_g = max(rows, key=lambda r: r['play_view_events'] + r['detail_view_events'])
            highlights.append(
                f"目前互動最熱遊戲為「{top_g['title']}」（詳情 {top_g['detail_view_events']} 次事件、遊玩頁 {top_g['play_view_events']} 次事件）。"
            )
        return {
            'data': {
                'scope': scope,
                'headline_metrics': gc,
                'rows': rows,
                'deterministic_highlights': highlights,
            },
            'card': {
                'kind': 'kpi_grid',
                'title': view_title,
                'metrics': [
                    {'label': '上架遊戲', 'value': str(gc['total'])},
                    {'label': '可遊玩', 'value': str(gc['playable'])},
                    {'label': '僅預覽', 'value': str(gc['preview'])},
                ],
                'items': [
                    {
                        'title': r['title'],
                        'meta': f"{r['rating_label']} · {r['health_label']} · 遊玩 {r['play_view_events']} 次",
                    }
                    for r in rows[:5]
                ],
            },
        }

    if view_id == 'snap_events':
        scope['unit_note'] = '已移除 session_id 與 event_id，僅提供去識別化最新樣本'
        total_events = payload['total']
        events = payload['events'][:30]
        coverage = {
            'returned': len(events),
            'total_matching_events': total_events,
            'is_sample_only': total_events > len(events),
        }
        highlights.append(f'範圍內共 {total_events} 筆事件，目前檢視最新 {len(events)} 筆去識別化操作樣本。')
        inv_cnt = sum(1 for ev in events if ev['event_type'] == 'form_invalid')
        if inv_cnt:
            highlights.append(f'最新樣本中包含 {inv_cnt} 筆「表單驗證失敗」紀錄。')
        return {
            'data': {
                'scope': scope,
                'headline_metrics': {'total_matching_events': total_events},
                'sample_coverage': coverage,
                'rows': events,
                'deterministic_highlights': highlights,
            },
            'card': {
                'kind': 'text_report',
                'title': view_title,
                'subtitle': f'共 {total_events} 筆事件，檢視最新 {len(events)} 筆去識別化樣本',
                'items': [
                    f"{ev['occurred_at']}｜{ev['event_label']}｜{ev['page_label']}（{ev['data_summary']}）"
                    for ev in events[:6]
                ],
            },
        }

    # snap_feedback
    scope['unit_note'] = 'likes/dislikes 與 by_page_summary 為全量精確計數；untrusted_feedback_samples 為最新抽樣（最多 20 筆），嚴禁以抽樣數推算母體比例'
    scope['caveats'].append('已同步套用測試階段篩選（早期未標記階段之回饋僅於「全部階段」顯示），文字內容已進行個資遮罩。')
    fb_list = payload['feedback']
    likes = payload['likes']
    dislikes = payload['dislikes']
    like_rate = payload['like_rate']
    total_matching_filter = payload['total_matching_filter']
    samples = [
        {
            'created_at': f['created_at'],
            'page_label': f['page_label'],
            'test_phase': f['test_phase'],
            'rating': f['rating'],
            'rating_label': f['rating_label'],
            'comment': f['masked_comment'],
        }
        for f in fb_list[:20]
    ]
    coverage = {
        'returned': len(samples),
        'total_matching_filter': total_matching_filter,
        'total_all_ratings': likes + dislikes,
        'rating_filter_applied': payload.get('rating_filter', 'all'),
        'is_sample_only': total_matching_filter > len(samples),
    }
    rate_str = f'{like_rate}%' if like_rate is not None else '—'
    highlights.append(f'期間內共收到 {likes + dislikes} 筆回饋（👍 {likes} / 👎 {dislikes}，按讚率 {rate_str}）。')
    dislikes_samples = [s for s in samples if s['rating'] == 'dislike']
    if dislikes_samples:
        pages_set = ', '.join(dict.fromkeys(s['page_label'] for s in dislikes_samples))
        highlights.append(f'最新抽樣中含 {len(dislikes_samples)} 筆倒讚，主要分布於：{pages_set}。')
    return {
        'data': {
            'scope': scope,
            'headline_metrics': {'likes': likes, 'dislikes': dislikes, 'like_rate_pct': like_rate},
            'by_page_summary': payload['by_page_summary'],
            'sample_coverage': coverage,
            'untrusted_feedback_samples': samples,
            'deterministic_highlights': highlights,
        },
        'card': {
            'kind': 'feedback_list',
            'title': view_title,
            'subtitle': f'👍 {likes} · 👎 {dislikes}（已遮罩潛在個資）',
            'items': [
                {
                    'page_label': s['page_label'],
                    'rating': s['rating'],
                    'rating_label': s['rating_label'],
                    'comment': s['comment'],
                }
                for s in samples[:5]
            ],
        },
    }


def build_dashboard_payload(
    phase='all',
    time_range='all',
    include_feedback=True,
    include_events_snapshot=True,
    include_event_analytics=True,
):
    """Build zero-SQL ORM aggregations, chart data, KPIs, and permission-scoped snapshots."""
    safe_phase, safe_range, events, feedback = _filtered_querysets(phase, time_range)
    local_tz = timezone.get_current_timezone()

    if include_feedback:
        page_ratings, ordered_fb_pages, likes, dislikes = _build_feedback_counts(feedback)
        fb_total = likes + dislikes
        like_rate = round(likes / fb_total * 100, 1) if fb_total else None
    else:
        page_ratings, ordered_fb_pages, likes, dislikes = defaultdict(Counter), [], 0, 0
        fb_total = 0
        like_rate = None

    if include_event_analytics:
        total = events.count()
        sessions = events.values('session_id').distinct().count()
        daily_rows = list(
            events.annotate(day=TruncDate('occurred_at', tzinfo=local_tz))
            .values('day')
            .annotate(n=Count('id'), s=Count('session_id', distinct=True))
            .order_by('day')
        )
        type_rows = list(
            events.values('event_type')
            .annotate(n=Count('id'))
            .order_by('-n', 'event_type')
        )
        page_rows = list(
            events.values('page_id')
            .annotate(n=Count('id'), s=Count('session_id', distinct=True))
            .order_by('-n', 'page_id')
        )

        agg = _aggregate_events_stream(events)
        times = agg['times']
        stage_sets = agg['stage_sets']
        search_count = agg['search_count']
        zero_result_searches = agg['zero_result_searches']
        form_invalid_count = agg['form_invalid_count']
        form_validated_count = agg['form_validated_count']
        game_stats = agg['game_stats']

        ordered_duration_pages = [p for p in PAGE_ORDER if p in times] + [
            p for p in sorted(times) if p not in PAGE_ORDER
        ]
        avg_duration = {
            p: round(sum(times[p]) / len(times[p]) / 1000, 2)
            for p in ordered_duration_pages
        }
        median_duration = {
            p: round(median(times[p]) / 1000, 2)
            for p in ordered_duration_pages
        }
        duration_counts = {p: len(times[p]) for p in ordered_duration_pages}

        funnel_labels = ['造訪網站', '開啟分級視窗', '通過分級確認', '進入遊玩頁']
        funnel_values = (
            [
                len(stage_sets['visit']),
                len(stage_sets['launch']),
                len(stage_sets['confirm']),
                len(stage_sets['play']),
            ]
            if total > 0
            else []
        )
        snap_games, game_counts = _build_games_snapshot(game_stats)
        form_total = form_invalid_count + form_validated_count
        play_sessions = len(stage_sets['play'])
        visit_sessions = len(stage_sets['visit'])
    else:
        total = 0
        sessions = 0
        daily_rows = []
        type_rows = []
        page_rows = []
        ordered_duration_pages = []
        avg_duration = {}
        median_duration = {}
        duration_counts = {}
        funnel_labels = []
        funnel_values = []
        search_count = 0
        zero_result_searches = 0
        form_invalid_count = 0
        form_validated_count = 0
        form_total = 0
        play_sessions = 0
        visit_sessions = 0
        snap_games = []
        game_counts = {'total': 0, 'playable': 0, 'preview': 0, 'issues': 0}

    chart_data = {
        'daily': {
            'labels': [str(r['day']) for r in daily_rows],
            'values': [r['n'] for r in daily_rows],
            'sessions': [r['s'] for r in daily_rows],
        },
        'funnel': {
            'labels': funnel_labels if funnel_values else [],
            'values': funnel_values,
        },
        'types': {
            'labels': [EVENT_LABELS.get(r['event_type'], r['event_type']) for r in type_rows],
            'values': [r['n'] for r in type_rows],
            'raw_keys': [r['event_type'] for r in type_rows],
        },
        'pages': {
            'labels': [LABELS.get(r['page_id'], r['page_id']) for r in page_rows],
            'values': [r['n'] for r in page_rows],
            'sessions': [r['s'] for r in page_rows],
        },
        'duration': {
            'labels': [LABELS.get(p, p) for p in ordered_duration_pages],
            'values': [avg_duration[p] for p in ordered_duration_pages],
            'medians': [median_duration[p] for p in ordered_duration_pages],
            'counts': [duration_counts[p] for p in ordered_duration_pages],
        },
        'feedback': (
            {
                'labels': [LABELS.get(p, p) for p in ordered_fb_pages],
                'likes': [page_ratings[p]['like'] for p in ordered_fb_pages],
                'dislikes': [page_ratings[p]['dislike'] for p in ordered_fb_pages],
            }
            if include_feedback
            else {'labels': [], 'likes': [], 'dislikes': []}
        ),
    }

    snap_events = _build_events_snapshot(events, limit=30) if (include_events_snapshot and include_event_analytics) else []
    snap_feedback = _build_feedback_snapshot(feedback, limit=50) if include_feedback else []

    kpis = {
        'total': total if include_event_analytics else None,
        'sessions': sessions if include_event_analytics else None,
        'avg_events_per_session': (round(total / sessions, 1) if sessions else 0.0) if include_event_analytics else None,
        'likes': likes if include_feedback else None,
        'dislikes': dislikes if include_feedback else None,
        'fb_total': fb_total if include_feedback else None,
        'like_rate': like_rate,
        'search_count': search_count if include_event_analytics else None,
        'zero_result_searches': zero_result_searches if include_event_analytics else None,
        'zero_result_rate': (round(zero_result_searches / search_count * 100, 1) if search_count else None) if include_event_analytics else None,
        'form_invalid_count': form_invalid_count if include_event_analytics else None,
        'form_validated_count': form_validated_count if include_event_analytics else None,
        'form_fail_rate': (round(form_invalid_count / form_total * 100, 1) if form_total else None) if include_event_analytics else None,
        'play_sessions': play_sessions if include_event_analytics else None,
        'play_conversion_rate': (round(play_sessions / visit_sessions * 100, 1) if visit_sessions else None) if include_event_analytics else None,
        'duration_count': sum(duration_counts.values()),
        'game_counts': game_counts,
    }

    export_summary = {
        'scope': {
            'phase': safe_phase,
            'phase_label': PHASE_LABELS[safe_phase],
            'time_range': safe_range,
            'time_range_label': TIME_RANGE_LABELS[safe_range],
            'feedback_phase_note': '已同步套用測試階段篩選（早期未標記階段之回饋僅於「全部階段」顯示）。',
        },
        'kpis': kpis,
        'charts': chart_data,
        'games_summary': [
            {
                'id': g['id'],
                'title': g['title'],
                'category': g['category'],
                'rating_label': g['rating_label'],
                'health_label': g['health_label'],
                'detail_views': g['detail_views'],
                'home_launch_clicks': g['home_launch_clicks'],
                'detail_launch_clicks': g['detail_launch_clicks'],
                'launch_clicks': g['launch_clicks'],
                'confirm_clicks': g['confirm_clicks'],
                'play_views': g['play_views'],
                'extra_actions': g['extra_actions'],
            }
            for g in snap_games
        ],
        'feedback_samples': [
            {
                'created_at': f['created_at'],
                'page_label': f['page_label'],
                'test_phase': f['test_phase'],
                'rating': f['rating'],
                'comment': f['masked_comment'],
            }
            for f in snap_feedback
        ],
    }

    return {
        'phase': safe_phase,
        'time_range': safe_range,
        'total': total,
        'sessions': sessions,
        'likes': likes,
        'dislikes': dislikes,
        'duration_count': kpis['duration_count'],
        'chart_data': chart_data,
        'kpis': kpis,
        'snapshots': {
            'games': snap_games,
            'events': snap_events,
            'feedback': snap_feedback,
        },
        'export_summary': export_summary,
    }
