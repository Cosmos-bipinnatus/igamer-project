from dataclasses import dataclass, field
import posixpath
import re
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

from django.db import close_old_connections, connection

from .analytics_queries import (
    LABELS,
    PHASE_LABELS,
    PHASES,
    TIME_RANGE_LABELS,
    TIME_RANGES,
    query_chart_view,
    query_snapshot_view,
)
from .constants import ALLOWED_GAME_FILES
from .models import Game

VIEW_CATALOG = {
    'daily': {
        'view_type': 'chart',
        'title': '每日事件與工作階段趨勢',
        'skeleton': 'chart_preview',
        'keywords': ['每日', '趨勢', '日期', '天', 'daily', '折線'],
    },
    'funnel': {
        'view_type': 'chart',
        'title': '核心任務轉換漏斗',
        'skeleton': 'chart_preview',
        'keywords': ['漏斗', '轉換', '流失', '卡關', '分級', '門檻', 'funnel'],
    },
    'types': {
        'view_type': 'chart',
        'title': '事件類型排行',
        'skeleton': 'chart_preview',
        'keywords': ['事件類型', '排行', '點擊', '搜尋', '表單', '驗證失敗', 'types'],
    },
    'pages': {
        'view_type': 'chart',
        'title': '各頁面事件與觸及階段',
        'skeleton': 'chart_preview',
        'keywords': ['頁面熱度', '各頁面', '熱度', '瀏覽', 'pages'],
    },
    'duration': {
        'view_type': 'chart',
        'title': '各頁面可見停留秒數',
        'skeleton': 'chart_preview',
        'keywords': ['停留時間', '待多久', '停留', '秒數', '中位數', '掛網', 'duration'],
    },
    'feedback': {
        'view_type': 'chart',
        'title': '各頁面回饋統計',
        'skeleton': 'chart_preview',
        'keywords': ['回饋統計', '按讚', '倒讚', '滿意度', '負評', 'feedback'],
    },
    'snap_games': {
        'view_type': 'snapshot',
        'title': '遊戲目錄與健康度快照',
        'skeleton': 'kpi_grid',
        'keywords': ['遊戲', '健康度', '可遊玩', '預覽', '封面', 'game'],
    },
    'snap_events': {
        'view_type': 'snapshot',
        'title': '近期行為事件樣本（去識別化）',
        'skeleton': 'text_report',
        'keywords': ['事件樣本', '原始事件', '操作紀錄', 'uievent'],
    },
    'snap_feedback': {
        'view_type': 'snapshot',
        'title': '近期文字回饋審閱',
        'skeleton': 'feedback_list',
        'keywords': ['文字回饋', '評論', '意見', '留言', '抱怨', '為什麼倒讚'],
    },
}

_SAFE_URL_RE = re.compile(r'^/[A-Za-z0-9\-_./?=&%]*\Z')
_FORBIDDEN_ADMIN_RE = re.compile(r'^/admin/games/(?:uievent|feedback)/(?:add|\d+/delete|\d+/change)(?:/|$)')


def is_safe_internal_url(url: str) -> bool:
    """Ensure navigation links are strictly allowlisted relative internal paths."""
    if not isinstance(url, str) or not url.startswith('/') or url.startswith('//'):
        return False
    lower = url.lower()
    if any(bad in lower for bad in ('javascript:', 'data:', 'vbscript:', '\\', '\x00')):
        return False
    if not _SAFE_URL_RE.match(url):
        return False
    parts = urlsplit(url)
    if parts.scheme or parts.netloc:
        return False
    raw_path = parts.path
    if '%' in raw_path or '//' in raw_path or '..' in raw_path.split('/'):
        return False
    decoded_path = unquote(raw_path).lower()
    if '%' in decoded_path or '\\' in decoded_path or '//' in decoded_path or '..' in decoded_path.split('/'):
        return False
    norm_path = posixpath.normpath(decoded_path)
    if not norm_path.startswith('/'):
        return False
    if _FORBIDDEN_ADMIN_RE.match(norm_path):
        return False
    if re.match(r'^/admin/games/(?:uievent|feedback)/.+', norm_path):
        # Strictly allow only changelist root and integer detail view (no add/delete/change/custom subpaths)
        if not re.fullmatch(r'/admin/games/(?:uievent|feedback)(?:/\d+)?/?', norm_path):
            return False
    return norm_path == '/' or norm_path.startswith('/games/') or norm_path.startswith('/admin/')


def _dashboard_url(view_id='daily', phase='all', time_range='all'):
    params = {}
    if view_id and view_id in VIEW_CATALOG:
        params['view'] = view_id
    if phase in ('peer_test', 'self_test'):
        params['phase'] = phase
    if time_range in TIME_RANGES and time_range != 'all':
        params['range'] = time_range
    qs = urlencode(params)
    return f'/admin/dashboard/?{qs}' if qs else '/admin/dashboard/'


def get_allowed_nav_routes(user) -> list[dict[str, Any]]:
    """Build permission-filtered allowlist of internal navigation destinations."""
    routes = [
        {
            'id': 'dash_home',
            'title': '行為分析與 AI 工作台',
            'subtitle': '進入 L2 統計圖表與介面分析副駕駛',
            'url': '/admin/dashboard/',
            'category': 'dashboard',
            'keywords': ['dashboard', '儀表板', '統計', '分析', '工作台', '首頁'],
        },
        {
            'id': 'dash_funnel',
            'title': '核心任務轉換漏斗圖',
            'subtitle': '查看首頁 → 詳情 → 分級 → 遊玩流失關卡',
            'url': _dashboard_url('funnel'),
            'category': 'chart',
            'keywords': ['漏斗', '轉換', '流失', '分級關卡', 'funnel'],
        },
        {
            'id': 'dash_daily',
            'title': '每日事件與工作階段趨勢',
            'subtitle': '查看每日測試量與工作階段變化',
            'url': _dashboard_url('daily'),
            'category': 'chart',
            'keywords': ['每日', '趨勢', '折線', 'daily'],
        },
        {
            'id': 'dash_types',
            'title': '事件類型排行圖',
            'subtitle': '檢查點擊、搜尋與表單驗證失敗占比',
            'url': _dashboard_url('types'),
            'category': 'chart',
            'keywords': ['事件類型', '排行', '表單', '搜尋', 'types'],
        },
        {
            'id': 'dash_duration',
            'title': '各頁面可見停留秒數',
            'subtitle': '比較平均值與中位數停留時間',
            'url': _dashboard_url('duration'),
            'category': 'chart',
            'keywords': ['停留', '秒數', '時間', 'duration'],
        },
        {
            'id': 'dash_feedback',
            'title': '各頁面回饋統計與評論審閱',
            'subtitle': '檢視按讚／倒讚分布與文字建議',
            'url': _dashboard_url('snap_feedback'),
            'category': 'chart',
            'keywords': ['回饋', '倒讚', '按讚', '評論', '意見', '負評'],
        },
        {
            'id': 'dash_games',
            'title': '遊戲目錄健康度快照',
            'subtitle': '檢視可遊玩狀態與遊戲互動熱度',
            'url': _dashboard_url('snap_games'),
            'category': 'snapshot',
            'keywords': ['健康度', '快照', '遊戲熱度'],
        },
        {
            'id': 'admin_index',
            'title': '後台管理總覽首頁',
            'subtitle': '檢視所有模組與最近管理動作',
            'url': '/admin/',
            'category': 'admin',
            'keywords': ['後台首頁', '總覽', 'admin'],
        },
        {
            'id': 'front_home',
            'title': 'i-Gamer 前台首頁',
            'subtitle': '前往玩家前台測試探索與行為追蹤',
            'url': '/',
            'category': 'frontend',
            'keywords': ['前台', '網站', '首頁', '玩家', '測試面板'],
        },
    ]

    if user.has_perm('games.view_game') or user.has_perm('games.change_game'):
        routes.append({
            'id': 'crud_games',
            'title': '遊戲清單管理 (CRUD)',
            'subtitle': '檢視或編輯遊戲名稱、分級、封面與檔案',
            'url': '/admin/games/game/',
            'category': 'crud',
            'keywords': ['遊戲清單', '遊戲管理', '編輯遊戲', '分級', 'game'],
        })
    if user.has_perm('games.add_game'):
        routes.append({
            'id': 'crud_games_add',
            'title': '新增遊戲資料',
            'subtitle': '建立新遊戲並設定分級與 HTML5 檔案',
            'url': '/admin/games/game/add/',
            'category': 'crud',
            'keywords': ['新增遊戲', '建立遊戲', '上架', 'add game'],
        })
    if user.has_perm('games.view_profile'):
        routes.append({
            'id': 'crud_profiles',
            'title': '會員檔案管理 (Profile)',
            'subtitle': '檢視會員出生日期與年齡分級資格',
            'url': '/admin/games/profile/',
            'category': 'crud',
            'keywords': ['會員', '生日', '年齡', 'profile'],
        })
    if user.has_perm('auth.view_user'):
        routes.append({
            'id': 'crud_users',
            'title': '帳號與員工權限管理 (User)',
            'subtitle': '管理使用者帳號與管理員權限',
            'url': '/admin/auth/user/',
            'category': 'crud',
            'keywords': ['帳號', '使用者', '權限', 'user', 'staff'],
        })
    if user.has_perm('games.view_uievent'):
        routes.append({
            'id': 'audit_events',
            'title': '行為事件原始紀錄（唯讀稽核）',
            'subtitle': '全量搜尋與篩選 UIEvent 紀錄（禁止增刪改）',
            'url': '/admin/games/uievent/',
            'category': 'audit',
            'keywords': ['原始事件', '行為事件', '稽核', 'uievent', '紀錄'],
        })
    if user.has_perm('games.view_feedback'):
        routes.append({
            'id': 'audit_feedback',
            'title': '文字回饋原始紀錄（唯讀稽核）',
            'subtitle': '全量搜尋與篩選 Feedback 紀錄（禁止增刪改）',
            'url': '/admin/games/feedback/',
            'category': 'audit',
            'keywords': ['回饋紀錄', '全部回饋', '稽核', 'feedback'],
        })
    return [r for r in routes if is_safe_internal_url(r['url'])]


@dataclass
class AgentContext:
    user: Any
    agent_mode: str  # 'global_nav' | 'context_analyst'
    view_type: str = 'chart'
    view_id: str = 'daily'
    phase: str = 'all'
    time_range: str = 'all'

    @property
    def context_key(self) -> str:
        return f'{self.view_type}:{self.view_id}:{self.phase}:{self.time_range}'


@dataclass
class ToolResult:
    tool_name: str
    skeleton: str
    title: str
    data: dict[str, Any]
    card: dict[str, Any]
    actions: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AgentTool:
    name: str
    description: str
    parameters_schema: dict[str, Any]
    skeleton: str
    title: str
    handler: Callable[[AgentContext, dict[str, Any]], ToolResult]

    def to_gemini_declaration(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'description': self.description,
            'parameters': self.parameters_schema,
        }


def _run_with_fresh_db(fn):
    close_old_connections()
    try:
        return fn()
    finally:
        connection.close()


def _detect_filters_from_query(query: str, default_phase='all', default_range='all'):
    q = (query or '').lower()
    phase = default_phase if default_phase in PHASES else 'all'
    time_range = default_range if default_range in TIME_RANGES else 'all'
    if '同儕' in q or 'peer' in q:
        phase = 'peer_test'
    elif '功能驗證' in q or '自測' in q or 'self' in q:
        phase = 'self_test'
    if '今天' in q or '今日' in q or 'today' in q:
        time_range = 'today'
    elif '7天' in q or '7 天' in q or '七天' in q or '本週' in q:
        time_range = '7d'
    elif '30天' in q or '30 天' in q or '本月' in q:
        time_range = '30d'
    return phase, time_range


def _exec_resolve_admin_navigation(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    query = str(args.get('query', '')).strip()[:200]
    arg_phase = str(args.get('phase', '')).strip()
    arg_range = str(args.get('time_range', '')).strip()
    phase, time_range = _detect_filters_from_query(
        query,
        arg_phase if arg_phase in PHASES else ctx.phase,
        arg_range if arg_range in TIME_RANGES else ctx.time_range,
    )

    routes = _run_with_fresh_db(lambda: get_allowed_nav_routes(ctx.user))
    q_lower = query.lower()
    scored = []
    for route in routes:
        score = 0
        for kw in route['keywords']:
            if kw in q_lower:
                score += 3 if len(kw) >= 2 else 1
        if route['title'].lower() in q_lower:
            score += 4
        if score > 0:
            item = dict(route)
            if item['category'] in ('dashboard', 'chart', 'snapshot'):
                # Apply detected phase/range onto dashboard deep-links
                target_view = 'daily'
                parsed_qs = parse_qs(urlsplit(item['url']).query)
                qs_view = (parsed_qs.get('view') or [''])[0]
                if qs_view in VIEW_CATALOG:
                    target_view = qs_view
                item['url'] = _dashboard_url(target_view, phase, time_range)
            scored.append((score, item))

    scored.sort(key=lambda x: -x[0])
    matched = [item for _, item in scored[:4]]
    if not matched:
        matched = routes[:4]

    actions = [
        {
            'kind': 'navigate',
            'label': m['title'],
            'subtitle': m['subtitle'],
            'url': m['url'],
        }
        for m in matched
        if is_safe_internal_url(m['url'])
    ]

    return ToolResult(
        tool_name='resolve_admin_navigation',
        skeleton='nav_actions',
        title='站內快速導覽結果',
        data={
            'query': query,
            'detected_phase': PHASE_LABELS.get(phase, '全部階段'),
            'detected_time_range': TIME_RANGE_LABELS.get(time_range, '全部時間'),
            'matched_routes': [
                {'title': a['label'], 'url': a['url'], 'subtitle': a['subtitle']}
                for a in actions
            ],
        },
        card={
            'kind': 'nav_actions',
            'title': '建議導覽入口',
            'subtitle': f"篩選條件：{PHASE_LABELS.get(phase)} · {TIME_RANGE_LABELS.get(time_range)}",
            'items': actions,
        },
        actions=actions,
    )


def _exec_find_game_shortcuts(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    keyword = str(args.get('keyword', '')).strip()[:80]

    def _query():
        can_edit_perm = ctx.user.has_perm('games.change_game')
        can_view_perm = ctx.user.has_perm('games.view_game')
        qs = Game.objects.all().order_by('-score', 'id')
        rows = list(qs.values('id', 'title', 'en_title', 'category', 'rating_label', 'game_file'))
        if keyword:
            kw = keyword.lower()
            tokens = [t for t in re.split(r'[\s,，。？?]+', kw) if len(t) >= 2]
            filtered = [
                r for r in rows
                if kw in r['title'].lower()
                or kw in r['en_title'].lower()
                or kw in r['category'].lower()
                or (r['title'] and r['title'].lower() in kw)
                or (r['en_title'] and len(r['en_title']) >= 2 and r['en_title'].lower() in kw)
                or any(
                    tok in r['title'].lower() or tok in r['en_title'].lower() or tok in r['category'].lower()
                    for tok in tokens
                )
            ]
            return (filtered[:5] if filtered else rows[:5]), can_edit_perm, can_view_perm
        return rows[:5], can_edit_perm, can_view_perm

    games, can_edit, can_view = _run_with_fresh_db(_query)
    actions = []
    game_items = []
    action_prefix = '編輯' if can_edit else '檢視'
    for g in games:
        edit_url = f"/admin/games/game/{g['id']}/change/"
        front_url = f"/games/{g['id']}/"
        if (can_edit or can_view) and is_safe_internal_url(edit_url):
            actions.append({
                'kind': 'navigate',
                'label': f"{action_prefix}：{g['title']}",
                'subtitle': f"{g['category']} · {g['rating_label']}",
                'url': edit_url,
            })
        if is_safe_internal_url(front_url):
            game_items.append({
                'id': g['id'],
                'title': g['title'],
                'category': g['category'],
                'rating_label': g['rating_label'],
                'playable': g['game_file'] in ALLOWED_GAME_FILES,
                'front_url': front_url,
            })

    return ToolResult(
        tool_name='find_game_shortcuts',
        skeleton='nav_actions',
        title='遊戲快捷定位',
        data={'keyword': keyword, 'games': game_items},
        card={
            'kind': 'nav_actions',
            'title': '遊戲管理捷徑',
            'subtitle': f"找到 {len(game_items)} 款遊戲",
            'items': actions,
        },
        actions=actions,
    )


def _exec_inspect_current_chart(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    vid = ctx.view_id
    meta = VIEW_CATALOG[vid]

    payload = _run_with_fresh_db(lambda: query_chart_view(vid, phase=ctx.phase, time_range=ctx.time_range))
    chart = payload['chart']
    stats = payload['kpi_context']

    scope_meta = {
        'view_id': vid,
        'view_title': meta['title'],
        'phase': ctx.phase,
        'phase_label': PHASE_LABELS[ctx.phase],
        'time_range': ctx.time_range,
        'time_range_label': TIME_RANGE_LABELS[ctx.time_range],
        'phase_applied': True,
    }
    if vid == 'feedback':
        scope_meta['note'] = '已同步套用測試階段篩選（早期未標記階段之回饋僅於「全部階段」顯示）。'

    summary_rows = []
    labels = chart.get('labels', [])
    if vid == 'feedback':
        likes = chart.get('likes', [])
        dislikes = chart.get('dislikes', [])
        for i, lbl in enumerate(labels):
            lk = likes[i] if i < len(likes) else 0
            dl = dislikes[i] if i < len(dislikes) else 0
            tot = lk + dl
            summary_rows.append({
                'label': lbl,
                'likes': lk,
                'dislikes': dl,
                'like_rate': f'{round(lk / tot * 100, 1)}%' if tot else '—',
            })
    else:
        values = chart.get('values', [])
        total_val = sum(v for v in values if isinstance(v, (int, float)))
        for i, lbl in enumerate(labels):
            val = values[i] if i < len(values) else 0
            row = {'label': lbl, 'value': val}
            if vid == 'duration':
                medians = chart.get('medians', [])
                counts = chart.get('counts', [])
                row['median'] = medians[i] if i < len(medians) else 0
                row['count'] = counts[i] if i < len(counts) else 0
            elif vid in ('daily', 'pages'):
                sessions_list = chart.get('sessions', [])
                row['sessions'] = sessions_list[i] if i < len(sessions_list) else 0
            elif vid == 'types' and total_val:
                row['share'] = f'{round(val / total_val * 100, 1)}%'
            summary_rows.append(row)

    return ToolResult(
        tool_name='inspect_current_chart',
        skeleton='chart_preview',
        title=f"讀取目前圖表：{meta['title']}",
        data={
            'scope_meta': scope_meta,
            'chart': chart,
            'rows': summary_rows,
            'kpi_context': stats,
        },
        card={
            'kind': 'chart_preview',
            'title': meta['title'],
            'subtitle': f"{scope_meta['phase_label']} · {scope_meta['time_range_label']}",
            'rows': summary_rows[:8],
            'empty': len(summary_rows) == 0,
            'note': scope_meta.get('note', ''),
        },
    )


def _exec_inspect_current_snapshot(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    vid = ctx.view_id
    meta = VIEW_CATALOG[vid]
    rating_filter = str(args.get('rating_filter', 'all')).strip()

    payload = _run_with_fresh_db(
        lambda: query_snapshot_view(
            vid,
            phase=ctx.phase,
            time_range=ctx.time_range,
            rating_filter=rating_filter,
        )
    )

    if vid == 'snap_games':
        games = payload['games']
        game_counts = payload['game_counts']
        return ToolResult(
            tool_name='inspect_current_snapshot',
            skeleton='kpi_grid',
            title='讀取遊戲目錄與健康度快照',
            data={
                'scope_meta': {
                    'view_id': vid,
                    'phase_label': PHASE_LABELS[ctx.phase],
                    'time_range_label': TIME_RANGE_LABELS[ctx.time_range],
                },
                'game_counts': game_counts,
                'games': [
                    {
                        'id': g['id'],
                        'title': g['title'],
                        'category': g['category'],
                        'rating_label': g['rating_label'],
                        'score': g['score'],
                        'health_label': g['health_label'],
                        'detail_views': g['detail_views'],
                        'home_launch_clicks': g['home_launch_clicks'],
                        'detail_launch_clicks': g['detail_launch_clicks'],
                        'launch_clicks': g['launch_clicks'],
                        'confirm_clicks': g['confirm_clicks'],
                        'play_views': g['play_views'],
                        'extra_actions': g['extra_actions'],
                    }
                    for g in games
                ],
            },
            card={
                'kind': 'kpi_grid',
                'title': meta['title'],
                'metrics': [
                    {'label': '上架遊戲', 'value': str(game_counts['total'])},
                    {'label': '可遊玩', 'value': str(game_counts['playable'])},
                    {'label': '僅預覽', 'value': str(game_counts['preview'])},
                ],
                'items': [
                    {
                        'title': g['title'],
                        'meta': f"{g['rating_label']} · {g['health_label']} · 遊玩 {g['play_views']} 次",
                    }
                    for g in games[:5]
                ],
            },
        )

    if vid == 'snap_events':
        total_events = payload['total']
        events = payload['events'][:30]
        return ToolResult(
            tool_name='inspect_current_snapshot',
            skeleton='text_report',
            title='讀取去識別化行為事件樣本',
            data={
                'scope_meta': {
                    'view_id': vid,
                    'phase_label': PHASE_LABELS[ctx.phase],
                    'time_range_label': TIME_RANGE_LABELS[ctx.time_range],
                    'privacy_note': '已移除 session_id 與 event_id，僅保留操作脈絡摘要。',
                },
                'total_matching_events': total_events,
                'sample_count': len(events),
                'events': events,
            },
            card={
                'kind': 'text_report',
                'title': meta['title'],
                'subtitle': f"共 {total_events} 筆事件，檢視最新 {len(events)} 筆去識別化樣本",
                'items': [
                    f"{ev['occurred_at']}｜{ev['event_label']}｜{ev['page_label']}（{ev['data_summary']}）"
                    for ev in events[:6]
                ],
            },
        )

    # snap_feedback
    fb_list = payload['feedback']
    likes = payload['likes']
    dislikes = payload['dislikes']
    like_rate = payload['like_rate']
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
    return ToolResult(
        tool_name='inspect_current_snapshot',
        skeleton='feedback_list',
        title='讀取去識別化文字回饋快照',
        data={
            'scope_meta': {
                'view_id': vid,
                'phase_label': PHASE_LABELS[ctx.phase],
                'time_range_label': TIME_RANGE_LABELS[ctx.time_range],
                'phase_applied': True,
                'rating_filter_applied': payload.get('rating_filter', 'all'),
                'note': '已同步套用測試階段篩選（早期未標記階段之回饋僅於「全部階段」顯示）；總讚數／倒讚數為該階段與時間範圍全量，評論清單另依 rating_filter 過濾並進行 PII 遮罩。',
            },
            'likes': likes,
            'dislikes': dislikes,
            'like_rate': like_rate,
            'untrusted_feedback_samples': samples,
        },
        card={
            'kind': 'feedback_list',
            'title': meta['title'],
            'subtitle': f"👍 {likes} · 👎 {dislikes}（已遮罩潛在個資）",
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
    )


def _exec_propose_view_switch(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    target = str(args.get('target_view_id', '')).strip()
    if target not in VIEW_CATALOG or target == ctx.view_id:
        return ToolResult(
            tool_name='propose_view_switch',
            skeleton='text_report',
            title='無效的視圖切換目標',
            data={'error': f'目標視圖「{target}」無效或與目前鎖定視圖相同。'},
            card={
                'kind': 'text_report',
                'title': '未執行視圖切換',
                'subtitle': '指定的目標視圖無效或與目前視圖相同。',
                'items': [],
            },
            actions=[],
        )
    target_meta = VIEW_CATALOG[target]
    reason = str(args.get('reason', '')).strip()[:200] or f"該問題需要檢視「{target_meta['title']}」的資料。"
    followup = str(args.get('followup_question', '')).strip()[:200]

    action = {
        'kind': 'switch_view',
        'label': f"切換至「{target_meta['title']}」",
        'subtitle': reason,
        'target_view_id': target,
        'target_view_type': target_meta['view_type'],
        'followup_question': followup,
    }
    return ToolResult(
        tool_name='propose_view_switch',
        skeleton='nav_actions',
        title='建議切換左側工作台視圖',
        data={
            'target_view_id': target,
            'target_title': target_meta['title'],
            'reason': reason,
            'followup_question': followup,
        },
        card={
            'kind': 'nav_actions',
            'title': '跨視圖切換提案',
            'subtitle': reason,
            'items': [action],
        },
        actions=[action],
    )


def get_tools_for_context(ctx: AgentContext) -> dict[str, AgentTool]:
    """Return strict allowlisted tools based on agent_mode and active_context."""
    if ctx.agent_mode == 'global_nav':
        tools = [
            AgentTool(
                name='resolve_admin_navigation',
                description='依管理員意圖解析站內後台管理與統計工作台的安全導覽路徑（含時間與測試階段篩選條件）。',
                parameters_schema={
                    'type': 'OBJECT',
                    'properties': {
                        'query': {'type': 'STRING', 'description': '管理員想前往的功能或查詢意圖'},
                        'phase': {'type': 'STRING', 'enum': ['all', 'peer_test', 'self_test']},
                        'time_range': {'type': 'STRING', 'enum': ['all', 'today', '7d', '30d']},
                    },
                    'required': ['query'],
                },
                skeleton='nav_actions',
                title='解析站內導覽路徑',
                handler=_exec_resolve_admin_navigation,
            ),
            AgentTool(
                name='find_game_shortcuts',
                description='依關鍵字搜尋遊戲清單，產生後台編輯與前台詳情捷徑（不含任何會員個資）。',
                parameters_schema={
                    'type': 'OBJECT',
                    'properties': {
                        'keyword': {'type': 'STRING', 'description': '遊戲名稱、英文名稱或分類關鍵字'},
                    },
                },
                skeleton='nav_actions',
                title='定位遊戲管理捷徑',
                handler=_exec_find_game_shortcuts,
            ),
        ]
        return {t.name: t for t in tools}

    # context_analyst: strictly locked to active view_type / view_id
    if ctx.view_id not in VIEW_CATALOG:
        return {}

    target_enum = [k for k in VIEW_CATALOG if k != ctx.view_id]
    switch_tool = AgentTool(
        name='propose_view_switch',
        description='當管理員問題超出目前左側工作台所顯示的視圖範圍時，建議切換到對應視圖並自動帶入追問。此工具不會讀取其他視圖資料。',
        parameters_schema={
            'type': 'OBJECT',
            'properties': {
                'target_view_id': {
                    'type': 'STRING',
                    'enum': target_enum,
                    'description': '目標工作台視圖代碼',
                },
                'reason': {'type': 'STRING', 'description': '為何建議切換至此視圖的白話說明'},
                'followup_question': {'type': 'STRING', 'description': '切換後可自動執行的追問句'},
            },
            'required': ['target_view_id', 'reason'],
        },
        skeleton='nav_actions',
        title='產生切換視圖提案',
        handler=_exec_propose_view_switch,
    )

    if ctx.view_type == 'chart' and VIEW_CATALOG[ctx.view_id]['view_type'] == 'chart':
        inspect_tool = AgentTool(
            name='inspect_current_chart',
            description=f"唯讀取得目前左側鎖定圖表「{VIEW_CATALOG[ctx.view_id]['title']}」的真實聚合數據與環境 KPI。",
            parameters_schema={
                'type': 'OBJECT',
                'properties': {
                    'include_stats': {'type': 'BOOLEAN', 'description': '是否附帶統計彙總'},
                },
            },
            skeleton='chart_preview',
            title=f"讀取「{VIEW_CATALOG[ctx.view_id]['title']}」數據",
            handler=_exec_inspect_current_chart,
        )
        return {inspect_tool.name: inspect_tool, switch_tool.name: switch_tool}

    if ctx.view_type == 'snapshot' and VIEW_CATALOG[ctx.view_id]['view_type'] == 'snapshot':
        meta = VIEW_CATALOG[ctx.view_id]
        inspect_tool = AgentTool(
            name='inspect_current_snapshot',
            description=f"唯讀取得目前左側鎖定脈絡快照「{meta['title']}」的脫敏資料。",
            parameters_schema={
                'type': 'OBJECT',
                'properties': {
                    'rating_filter': {
                        'type': 'STRING',
                        'enum': ['all', 'like', 'dislike'],
                        'description': '僅回饋快照適用：篩選全部、按讚或倒讚',
                    },
                },
            },
            skeleton=meta['skeleton'],
            title=f"讀取「{meta['title']}」資料",
            handler=_exec_inspect_current_snapshot,
        )
        return {inspect_tool.name: inspect_tool, switch_tool.name: switch_tool}

    return {}
