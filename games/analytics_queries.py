from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
import re
from statistics import median

from django.conf import settings
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from .constants import ALLOWED_GAME_FILES, CONTROLS_LABELS, sanitize_gradient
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
    'peer_test': '同儕測試',
    'self_test': '功能驗證',
}
PHASES = {'all', 'peer_test', 'self_test'}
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
_TAG_RE = re.compile(r'</?untrusted_[a-z_]+[^>]*>', re.IGNORECASE)
_CSV_FORMULA_RE = re.compile(r'^[\s\t\r\n]*[=+\-@]|^[\t\r\n]')


def safe_csv_cell(raw) -> str:
    """Neutralize spreadsheet formula injection including leading whitespace/newlines."""
    s = '' if raw is None else str(raw)
    if _CSV_FORMULA_RE.match(s):
        return "'" + s
    return s


def mask_pii(text, max_len=250):
    """Mask email, card, phone, and ID numbers (including adjacent to CJK), strip control tags."""
    if not isinstance(text, str):
        return ''
    cleaned = _CTRL_RE.sub(' ', text)
    cleaned = _TAG_RE.sub('', cleaned)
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
    if safe_phase in ('peer_test', 'self_test'):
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
    snap_games = []
    for g in all_games:
        health_status, health_label = get_game_health(g.game_file)
        if health_status == 'playable':
            playable_count += 1
        elif health_status == 'preview':
            preview_count += 1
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
    return snap_games, {'total': len(all_games), 'playable': playable_count, 'preview': preview_count}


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
        kpi_context['launch_confirm_drop'] = len(agg['raw_launch_sessions'] - agg['raw_confirm_sessions'])

    return {'phase': safe_phase, 'time_range': safe_range, 'chart': chart, 'kpi_context': kpi_context}


def query_snapshot_view(view_id, phase='all', time_range='all', rating_filter='all'):
    """Lightweight targeted query for Agent 2 snapshot inspection."""
    safe_phase, safe_range, events, feedback = _filtered_querysets(phase, time_range)

    if view_id == 'snap_games':
        agg = _aggregate_events_stream(events.filter(event_type__in=('page_view', 'button_click')))
        games, game_counts = _build_games_snapshot(agg['game_stats'])
        return {'phase': safe_phase, 'time_range': safe_range, 'games': games, 'game_counts': game_counts}

    if view_id == 'snap_events':
        total = events.count()
        snap_events = _build_events_snapshot(events, limit=30)
        return {'phase': safe_phase, 'time_range': safe_range, 'total': total, 'events': snap_events}

    # snap_feedback
    _, _, likes, dislikes = _build_feedback_counts(feedback)
    fb_total = likes + dislikes
    fb_qs = feedback.filter(rating=rating_filter) if rating_filter in ('like', 'dislike') else feedback
    snap_feedback = _build_feedback_snapshot(fb_qs, limit=50)
    return {
        'phase': safe_phase,
        'time_range': safe_range,
        'rating_filter': rating_filter if rating_filter in ('like', 'dislike') else 'all',
        'likes': likes,
        'dislikes': dislikes,
        'like_rate': round(likes / fb_total * 100, 1) if fb_total else None,
        'feedback': snap_feedback,
    }


def build_dashboard_payload(phase='all', time_range='all'):
    """Build zero-SQL ORM aggregations, chart data, KPIs, and de-identified snapshots."""
    safe_phase, safe_range, events, feedback = _filtered_querysets(phase, time_range)
    local_tz = timezone.get_current_timezone()

    total = events.count()
    sessions = events.values('session_id').distinct().count()
    page_ratings, ordered_fb_pages, likes, dislikes = _build_feedback_counts(feedback)
    fb_total = likes + dislikes
    like_rate = round(likes / fb_total * 100, 1) if fb_total else None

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
        'feedback': {
            'labels': [LABELS.get(p, p) for p in ordered_fb_pages],
            'likes': [page_ratings[p]['like'] for p in ordered_fb_pages],
            'dislikes': [page_ratings[p]['dislike'] for p in ordered_fb_pages],
        },
    }

    snap_games, game_counts = _build_games_snapshot(game_stats)
    snap_events = _build_events_snapshot(events, limit=30)
    snap_feedback = _build_feedback_snapshot(feedback, limit=50)

    # KPI summary
    form_total = form_invalid_count + form_validated_count
    play_sessions = len(stage_sets['play'])
    visit_sessions = len(stage_sets['visit'])
    kpis = {
        'total': total,
        'sessions': sessions,
        'avg_events_per_session': round(total / sessions, 1) if sessions else 0.0,
        'likes': likes,
        'dislikes': dislikes,
        'fb_total': fb_total,
        'like_rate': like_rate,
        'search_count': search_count,
        'zero_result_searches': zero_result_searches,
        'zero_result_rate': round(zero_result_searches / search_count * 100, 1) if search_count else None,
        'form_invalid_count': form_invalid_count,
        'form_validated_count': form_validated_count,
        'form_fail_rate': round(form_invalid_count / form_total * 100, 1) if form_total else None,
        'play_sessions': play_sessions,
        'play_conversion_rate': round(play_sessions / visit_sessions * 100, 1) if visit_sessions else None,
        'duration_count': sum(duration_counts.values()),
        'game_counts': game_counts,
    }

    # Rule-based UX insights
    insights = []
    if page_rows:
        top_page = page_rows[0]
        insights.append({
            'kind': 'info',
            'title': '操作熱點頁面',
            'text': f"操作最多：{LABELS.get(top_page['page_id'], top_page['page_id'])}（{top_page['n']} 筆事件，觸及 {top_page['s']} 個工作階段）。建議檢查主要任務入口，並以相同任務比較改版前後的操作步驟。",
        })
    if avg_duration:
        max_p = max(avg_duration, key=avg_duration.get)
        insights.append({
            'kind': 'warn',
            'title': '可見停留時間分布',
            'text': f"單次連續可見區段最長：{LABELS.get(max_p, max_p)}（平均 {avg_duration[max_p]} 秒／中位數 {median_duration[max_p]} 秒）。可能是閱讀或遊玩需求，也可能是卡關，須搭配回饋與任務測試。",
        })
    launch_drop = len(agg['raw_launch_sessions'] - agg['raw_confirm_sessions'])
    if launch_drop > 0:
        insights.append({
            'kind': 'warn',
            'title': '分級確認流失',
            'text': f"共有 {len(agg['raw_launch_sessions'])} 個階段開啟分級視窗，其中 {launch_drop} 個階段未通過分級確認（可能因 12+/18+ 需註冊登入或年齡未達）。",
        })
    if zero_result_searches > 0:
        insights.append({
            'kind': 'warn',
            'title': '搜尋零結果提示',
            'text': f"偵測到 {zero_result_searches} 次搜尋無符合遊戲（佔搜尋總數 {kpis['zero_result_rate']}%）。建議檢查遊戲標籤與中英文關鍵字涵蓋率。",
        })
    if form_invalid_count > 0:
        insights.append({
            'kind': 'warn',
            'title': '表單驗證摩擦',
            'text': f"發生 {form_invalid_count} 次表單驗證失敗（失敗率 {kpis['form_fail_rate']}%）。建議檢視註冊密碼或必填提示是否足夠醒目。",
        })
    if fb_total:
        insights.append({
            'kind': 'good' if like_rate >= 70 else 'warn',
            'title': '整體回饋滿意度',
            'text': f"回饋按讚率 {like_rate:.1f}%（{likes}/{fb_total}）。逐筆檢視倒讚原因後再提出改善。",
        })
    if not insights:
        insights.append({
            'kind': 'neutral',
            'title': '尚待蒐集測試資料',
            'text': '目前沒有足夠的實際紀錄，請先進行網站測試與回饋蒐集。',
        })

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
        'rule_insights': [item['text'] for item in insights],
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
        'insights': [item['text'] for item in insights],
        'insight_cards': insights,
        'kpis': kpis,
        'snapshots': {
            'games': snap_games,
            'events': snap_events,
            'feedback': snap_feedback,
        },
        'export_summary': export_summary,
    }
