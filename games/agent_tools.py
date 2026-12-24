from dataclasses import dataclass, field
import re
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.db import close_old_connections, connection

from .agent_policy import (  # noqa: F401
    AgentContext,
    ScopePolicy,
    VIEW_CATALOG,
    build_dashboard_url,
    can_access_analytics,
    can_view_event_analytics,
    is_safe_internal_url,
    parse_bounded_int,
)
from .analytics_queries import (
    PHASE_LABELS,
    PHASES,
    TIME_RANGE_LABELS,
    TIME_RANGES,
    _aggregate_events_stream,
    _filtered_querysets,
    build_view_fact,
    get_game_health,
)
from .catalog import inspect_game_html_contract, load_catalog_entries
from .constants import (
    ALLOWED_GAME_FILES,
    CONTROLS_LABELS,
    GAME_CATEGORIES,
    GRADIENT_RE,
    RATING_PRESETS,
)
from .game_proposals import PROPOSABLE_GAME_FIELDS, create_game_update_proposal
from .models import Game

# Backwards-compatible alias
get_allowed_nav_routes = ScopePolicy.get_allowed_nav_routes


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
    if '一般使用' in q or '正式' in q or re.search(r'\blive\b', q):
        phase = 'live'
    elif '同儕' in q or re.search(r'\bpeer\b', q):
        phase = 'peer_test'
    elif '功能驗證' in q or '自測' in q or re.search(r'\bself\b', q):
        phase = 'self_test'
    if '今天' in q or '今日' in q or 'today' in q:
        time_range = 'today'
    elif '7天' in q or '7 天' in q or '七天' in q or '本週' in q:
        time_range = '7d'
    elif '30天' in q or '30 天' in q or '本月' in q:
        time_range = '30d'
    return phase, time_range


def score_navigation_matches(user, query: str, default_phase='all', default_range='all') -> tuple[int, list[dict[str, Any]], str, str]:
    """Score permission-filtered navigation routes for a user query."""
    phase, time_range = _detect_filters_from_query(query, default_phase, default_range)
    routes = _run_with_fresh_db(lambda: ScopePolicy.get_allowed_nav_routes(user))
    q_lower = (query or '').strip().lower()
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
                target_view = 'daily'
                parsed_qs = parse_qs(urlsplit(item['url']).query)
                qs_view = (parsed_qs.get('view') or [''])[0]
                if qs_view in VIEW_CATALOG:
                    target_view = qs_view
                item['url'] = build_dashboard_url(target_view, phase, time_range)
            scored.append((score, item))

    scored.sort(key=lambda x: -x[0])
    best_score = scored[0][0] if scored else 0
    matched = [item for _, item in scored[:4]] if scored else routes[:4]
    return best_score, matched, phase, time_range


def match_games_for_query(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Dynamically match games from DB (title, en_title, category, tags, game_file)."""
    keyword = (query or '').strip()[:80]

    def _query():
        rows = list(
            Game.objects.all()
            .order_by('-score', 'id')
            .values('id', 'title', 'en_title', 'category', 'rating_label', 'tags', 'game_file')
        )
        if not keyword:
            return rows[:limit]
        kw = keyword.lower()
        tokens = [t for t in re.split(r'[\s,，。？?、/]+', kw) if len(t) >= 2]
        matched = []
        for r in rows:
            title_l = (r['title'] or '').lower()
            en_l = (r['en_title'] or '').lower()
            cat_l = (r['category'] or '').lower()
            tags_l = (r['tags'] or '').lower()
            file_l = (r['game_file'] or '').lower()
            haystack = f'{title_l} {en_l} {cat_l} {tags_l} {file_l}'
            if (
                kw in haystack
                or (title_l and title_l in kw)
                or (en_l and len(en_l) >= 2 and en_l in kw)
                or any(tok in haystack for tok in tokens)
            ):
                matched.append(r)
        return matched[:limit]

    return _run_with_fresh_db(_query)


def build_nav_tool_result(
    query: str,
    matched: list[dict[str, Any]],
    phase: str,
    time_range: str,
) -> ToolResult:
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


def _exec_resolve_admin_navigation(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    query = str(args.get('query', '')).strip()[:200]
    arg_phase = str(args.get('phase', '')).strip()
    arg_range = str(args.get('time_range', '')).strip()
    _, matched, phase, time_range = score_navigation_matches(
        ctx.user,
        query,
        arg_phase if arg_phase in PHASES else ctx.phase,
        arg_range if arg_range in TIME_RANGES else ctx.time_range,
    )
    return build_nav_tool_result(query, matched, phase, time_range)


def build_game_shortcuts_result(ctx: AgentContext, keyword: str, games: list[dict[str, Any]]) -> ToolResult:
    can_edit = ctx.user.has_perm('games.change_game')
    action_prefix = '編輯' if can_edit else '檢視'
    actions = []
    game_items = []
    for g in games:
        edit_url = f"/admin/games/game/{g['id']}/change/"
        front_url = f"/games/{g['id']}/"
        if is_safe_internal_url(edit_url):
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
            'subtitle': f'找到 {len(game_items)} 款遊戲',
            'items': actions,
        },
        actions=actions,
    )


def _exec_find_game_shortcuts(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    if not ScopePolicy.can_use_game_tools(ctx.user):
        raise PermissionError('缺少遊戲檢視權限')

    keyword = str(args.get('keyword', '')).strip()[:80]
    games = match_games_for_query(keyword, limit=5)
    if not games:
        games = match_games_for_query('', limit=5)
    return build_game_shortcuts_result(ctx, keyword, games)


def _exec_inspect_current_chart(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    cached = ctx.prefetched_results.get('inspect_current_chart')
    if cached is not None:
        return cached
    vid = ctx.view_id
    meta = VIEW_CATALOG[vid]
    fact = _run_with_fresh_db(lambda: build_view_fact(vid, phase=ctx.phase, time_range=ctx.time_range))
    return ToolResult(
        tool_name='inspect_current_chart',
        skeleton='chart_preview',
        title=f"讀取目前圖表：{meta['title']}",
        data=fact['data'],
        card=fact['card'],
    )


def _exec_inspect_current_snapshot(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    vid = ctx.view_id
    meta = VIEW_CATALOG[vid]
    rating_filter = str(args.get('rating_filter', 'all')).strip() if vid == 'snap_feedback' else 'all'
    if vid == 'snap_games' and 'inspect_current_snapshot' in ctx.prefetched_results:
        return ctx.prefetched_results['inspect_current_snapshot']

    fact = _run_with_fresh_db(
        lambda: build_view_fact(
            vid,
            phase=ctx.phase,
            time_range=ctx.time_range,
            rating_filter=rating_filter,
            spotlight_nonce=ctx.spotlight_nonce if vid == 'snap_feedback' else '',
        )
    )
    return ToolResult(
        tool_name='inspect_current_snapshot',
        skeleton=meta['skeleton'],
        title=f"讀取目前快照：{meta['title']}",
        data=fact['data'],
        card=fact['card'],
    )


def _exec_propose_view_switch(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    target = str(args.get('target_view_id', '')).strip()
    allowed_targets = ScopePolicy.allowed_switch_targets(ctx)
    if target not in allowed_targets:
        return ToolResult(
            tool_name='propose_view_switch',
            skeleton='text_report',
            title='無效或未授權的視圖切換目標',
            data={'error': f'目標視圖「{target}」無效、與目前視圖相同，或您沒有檢視權限。'},
            card={
                'kind': 'text_report',
                'title': '未執行視圖切換',
                'subtitle': '指定的目標視圖無效或不在授權範圍內。',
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


def _exec_inspect_game_health(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    """Inspect Game metadata & HTML5 sandbox contract health (strictly zero PII)."""
    if not ScopePolicy.can_use_game_tools(ctx.user):
        raise PermissionError('缺少遊戲檢視權限')

    cached = ctx.prefetched_results.get('inspect_game_health')
    if cached is not None and not args:
        return cached

    raw_gid = args.get('game_id')
    if raw_gid is None and ctx.page_scope == 'game_changeform' and ctx.game_id:
        raw_gid = ctx.game_id
    target_gid = None
    if raw_gid is not None:
        parsed_gid, err_kind = parse_bounded_int(raw_gid)
        if not err_kind and parsed_gid:
            target_gid = parsed_gid

    filter_status = str(args.get('filter_status', 'all')).strip()
    if filter_status not in ('all', 'playable', 'preview', 'missing_asset'):
        filter_status = 'all'

    include_analytics = can_view_event_analytics(ctx.user)

    def _query():
        qs = Game.objects.all().order_by('-score', 'id')
        if target_gid:
            qs = qs.filter(pk=target_gid)
        games = list(qs)

        used_files = set(
            Game.objects.exclude(game_file='').values_list('game_file', flat=True)
        )
        available_unused_files = sorted(f for f in ALLOWED_GAME_FILES if f not in used_files)

        catalog_by_file = {
            e.get('game_file'): e
            for e in load_catalog_entries()
            if isinstance(e, dict) and e.get('game_file')
        }

        # Strict RBAC: ONLY query UIEvent aggregates when user has analytics permission
        game_stats = {}
        if include_analytics:
            _, _, events_qs, _ = _filtered_querysets(ctx.phase, ctx.time_range)
            agg = _aggregate_events_stream(events_qs.filter(event_type__in=('page_view', 'button_click')))
            game_stats = agg['game_stats']

        rows = []
        counts = {'total': 0, 'playable': 0, 'preview': 0, 'issues': 0}
        for g in games:
            health_status, health_label = get_game_health(g.game_file)
            counts['total'] += 1
            if health_status == 'playable':
                counts['playable'] += 1
            elif health_status == 'preview':
                counts['preview'] += 1
            else:
                counts['issues'] += 1

            if filter_status != 'all' and health_status != filter_status:
                continue

            metadata_warnings = []
            if g.rating_level not in RATING_PRESETS:
                metadata_warnings.append(f'年齡下限 {g.rating_level} 非標準分級')
            elif not (g.rating_label or '').strip().startswith(f'{g.rating_level}+'):
                metadata_warnings.append(f'分級標籤「{g.rating_label}」與年齡下限 {g.rating_level}+ 前綴不一致')
            if not GRADIENT_RE.match((g.cover_gradient or '').strip()):
                metadata_warnings.append('封面漸層格式不符安全規則')

            contract_errors = []
            contract_warnings = []
            provenance = {}
            if health_status == 'playable':
                asset_path = settings.BASE_DIR / 'games_assets' / g.game_file
                try:
                    html_text = asset_path.read_text(encoding='utf-8')
                    rep = inspect_game_html_contract(html_text, filename=g.game_file)
                    contract_errors = rep['errors']
                    contract_warnings = rep['warnings']
                except OSError:
                    contract_errors = ['無法讀取沙盒檔案內容']
                cat_entry = catalog_by_file.get(g.game_file)
                if cat_entry and isinstance(cat_entry.get('provenance'), dict):
                    provenance = {
                        'origin': cat_entry['provenance'].get('origin', ''),
                        'license': cat_entry['provenance'].get('license', ''),
                    }

            row: dict[str, Any] = {
                'id': g.id,
                'title': g.title,
                'en_title': g.en_title,
                'category': g.category,
                'rating_level': g.rating_level,
                'rating_label': g.rating_label,
                'rating_desc': g.rating_desc,
                'players': g.players,
                'tags': g.tags,
                'description': g.description[:400],
                'cover_gradient': g.cover_gradient,
                'controls_type': g.controls_type,
                'controls_label': CONTROLS_LABELS.get(g.controls_type, g.controls_type),
                'game_file': g.game_file,
                'health_status': health_status,
                'health_label': health_label,
                'metadata_warnings': metadata_warnings,
                'contract_errors': contract_errors,
                'contract_warnings': contract_warnings,
                'provenance': provenance,
            }
            if include_analytics:
                st = game_stats.get(g.id, {})
                row['interaction_metrics'] = {
                    'detail_view_events': st.get('detail', 0),
                    'launch_click_events': st.get('launch', 0),
                    'confirm_click_events': st.get('confirm', 0),
                    'play_view_events': st.get('play', 0),
                }
            rows.append(row)

        return rows, counts, available_unused_files

    rows, counts, available_unused_files = _run_with_fresh_db(_query)

    highlights = [
        f"共檢查 {counts['total']} 款遊戲（可遊玩 {counts['playable']} 款／僅預覽 {counts['preview']} 款／檔案異常 {counts['issues']} 款）。",
    ]
    warned = [r for r in rows if r['metadata_warnings'] or r['contract_errors'] or r['contract_warnings']]
    if warned:
        for w in warned[:3]:
            notes = w['metadata_warnings'] + w['contract_errors'] + w['contract_warnings']
            highlights.append(f"留意「{w['title']}」：{'；'.join(notes[:2])}")
    else:
        highlights.append('所有檢查遊戲的沙盒合約、白名單與分級前綴皆符合規範。')

    if not include_analytics:
        highlights.append('（依最小權限原則，目前角色僅檢視遊戲設定與沙盒合約健康度，不含玩家行為事件統計。）')

    card_items = []
    for r in rows[:6]:
        extra = ''
        if include_analytics and 'interaction_metrics' in r:
            extra = f" · 遊玩 {r['interaction_metrics']['play_view_events']} 次"
        warn_count = len(r['metadata_warnings']) + len(r['contract_errors']) + len(r['contract_warnings'])
        warn_tag = f' · ⚠️ {warn_count} 提醒' if warn_count else ''
        card_items.append({
            'title': f"#{r['id']} {r['title']}",
            'meta': f"{r['rating_label']} · {r['health_label']}{extra}{warn_tag}",
        })

    return ToolResult(
        tool_name='inspect_game_health',
        skeleton='kpi_grid',
        title='遊戲設定與沙盒合約健康度診斷',
        data={
            'scope': {
                'page_scope': ctx.page_scope,
                'analytics_included': include_analytics,
                'privacy_note': '零個資邊界：不包含任何會員、Profile、session_id 或文字回饋。',
            },
            'counts': counts,
            'available_unused_game_files': available_unused_files,
            'rows': rows,
            'deterministic_highlights': highlights,
        },
        card={
            'kind': 'kpi_grid',
            'title': '遊戲設定與沙盒健康度',
            'metrics': [
                {'label': '遊戲總數', 'value': str(counts['total'])},
                {'label': '可遊玩', 'value': str(counts['playable'])},
                {'label': '僅預覽', 'value': str(counts['preview'])},
            ],
            'items': card_items,
        },
    )


def _exec_propose_game_update(ctx: AgentContext, args: dict[str, Any]) -> ToolResult:
    """Dry-run game edit proposal generator (NEVER mutates Game directly)."""
    if ctx.is_tainted or not ScopePolicy.can_propose_game_update(ctx):
        raise PermissionError('目前頁面或帳號權限不允許建立遊戲變更提案。')

    raw_gid = args.get('game_id')
    if raw_gid is None and ctx.page_scope == 'game_changeform' and ctx.game_id:
        raw_gid = ctx.game_id
    target_gid, err_kind = parse_bounded_int(raw_gid)
    if err_kind or target_gid is None:
        return ToolResult(
            tool_name='propose_game_update',
            skeleton='text_report',
            title='無效的遊戲編號',
            data={'error': 'game_id 必須為有效正整數。'},
            card={'kind': 'text_report', 'title': '無法建立提案', 'subtitle': 'game_id 格式錯誤', 'items': []},
        )
    if ctx.page_scope == 'game_changeform' and ctx.game_id and target_gid != ctx.game_id:
        return ToolResult(
            tool_name='propose_game_update',
            skeleton='text_report',
            title='超出目前編輯頁範圍',
            data={'error': f'目前位於遊戲 #{ctx.game_id} 編輯頁，僅可針對此遊戲建立變更提案。'},
            card={'kind': 'text_report', 'title': '無法跨遊戲提案', 'subtitle': f'僅限修改遊戲 #{ctx.game_id}', 'items': []},
        )

    changes = args.get('changes')
    if not isinstance(changes, dict):
        return ToolResult(
            tool_name='propose_game_update',
            skeleton='text_report',
            title='缺少變更欄位',
            data={'error': 'changes 必須為包含受控欄位的 JSON 物件。'},
            card={'kind': 'text_report', 'title': '無法建立提案', 'subtitle': '未指定要修改的欄位', 'items': []},
        )

    reason = str(args.get('reason', '')).strip()[:300]
    ai_mode = ctx.ai_mode if ctx.ai_mode in ('gemini', 'local_rule') else 'local_rule'

    try:
        proposal, payload = _run_with_fresh_db(
            lambda: create_game_update_proposal(
                user=ctx.user,
                game_id=target_gid,
                changes=changes,
                reason=reason,
                ai_mode=ai_mode,
            )
        )
    except (ValueError, PermissionError) as exc:
        return ToolResult(
            tool_name='propose_game_update',
            skeleton='text_report',
            title='變更提案驗證未通過',
            data={'error': str(exc)},
            card={
                'kind': 'text_report',
                'title': '提案校驗未通過（未修改資料）',
                'subtitle': str(exc),
                'items': [],
            },
        )

    if proposal is None:
        return ToolResult(
            tool_name='propose_game_update',
            skeleton='text_report',
            title='資料已與目標一致',
            data=payload,
            card={
                'kind': 'text_report',
                'title': '無須變更',
                'subtitle': payload.get('message', '目前欄位值已與目標設定相同。'),
                'items': [],
            },
        )

    return ToolResult(
        tool_name='propose_game_update',
        skeleton='kpi_grid',
        title=f"已產生遊戲變更確認卡（#{proposal.pk}）",
        data={
            'proposal_id': proposal.pk,
            'status': proposal.status,
            'risk_level': proposal.risk_level,
            'game_id': payload['game_id'],
            'game_title': payload['game_title'],
            'diffs': payload['diffs'],
            'warnings': payload['warnings'],
            'note': '此工具僅完成乾跑驗證並建立待確認提案，尚未寫入資料庫；請管理員審閱確認卡後親手點擊「確認套用變更」。',
        },
        card=payload,
    )


def get_tools_for_context(ctx: AgentContext) -> dict[str, AgentTool]:
    """Return strict RBAC & Taint-Isolated allowlisted tools for the current AgentContext."""
    tools: dict[str, AgentTool] = {}

    nav_tool = AgentTool(
        name='resolve_admin_navigation',
        description='依管理員意圖解析站內後台管理與統計工作台的安全導覽路徑（僅限目前帳號具權限之頁面）。',
        parameters_schema={
            'type': 'OBJECT',
            'properties': {
                'query': {'type': 'STRING', 'description': '管理員想前往的功能或查詢意圖'},
                'phase': {'type': 'STRING', 'enum': ['all', 'live', 'peer_test', 'self_test']},
                'time_range': {'type': 'STRING', 'enum': ['all', 'today', '7d', '30d']},
            },
            'required': ['query'],
        },
        skeleton='nav_actions',
        title='解析站內導覽路徑',
        handler=_exec_resolve_admin_navigation,
    )
    tools[nav_tool.name] = nav_tool

    if ScopePolicy.can_use_game_tools(ctx.user):
        game_shortcut_tool = AgentTool(
            name='find_game_shortcuts',
            description='依關鍵字搜尋遊戲清單，產生後台編輯與前台詳情捷徑（不含任何會員個資）。',
            parameters_schema={
                'type': 'OBJECT',
                'properties': {
                    'keyword': {'type': 'STRING', 'description': '遊戲名稱、英文名稱、分類或標籤關鍵字'},
                },
            },
            skeleton='nav_actions',
            title='定位遊戲管理捷徑',
            handler=_exec_find_game_shortcuts,
        )
        tools[game_shortcut_tool.name] = game_shortcut_tool

    if ctx.page_scope == 'dashboard':
        if ctx.view_id not in VIEW_CATALOG:
            return tools

        allowed_targets = ScopePolicy.allowed_switch_targets(ctx)
        if allowed_targets:
            switch_tool = AgentTool(
                name='propose_view_switch',
                description='當管理員問題超出目前左側工作台鎖定視圖範圍時，建議切換到對應授權視圖並自動帶入追問。',
                parameters_schema={
                    'type': 'OBJECT',
                    'properties': {
                        'target_view_id': {
                            'type': 'STRING',
                            'enum': allowed_targets,
                            'description': '目標工作台視圖代碼（僅限已授權視圖）',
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
            tools[switch_tool.name] = switch_tool

        if ctx.view_type == 'chart' and VIEW_CATALOG[ctx.view_id]['view_type'] == 'chart':
            inspect_chart = AgentTool(
                name='inspect_current_chart',
                description=f"唯讀取得目前鎖定圖表「{VIEW_CATALOG[ctx.view_id]['title']}」的真實聚合數據。",
                parameters_schema={'type': 'OBJECT', 'properties': {}},
                skeleton='chart_preview',
                title=f"讀取「{VIEW_CATALOG[ctx.view_id]['title']}」數據",
                handler=_exec_inspect_current_chart,
            )
            tools[inspect_chart.name] = inspect_chart

        elif ctx.view_type == 'snapshot' and VIEW_CATALOG[ctx.view_id]['view_type'] == 'snapshot':
            meta = VIEW_CATALOG[ctx.view_id]
            snap_props: dict[str, Any] = {}
            if ctx.view_id == 'snap_feedback':
                snap_props['rating_filter'] = {
                    'type': 'STRING',
                    'enum': ['all', 'like', 'dislike'],
                    'description': '篩選全部、按讚或倒讚文字回饋',
                }
            inspect_snap = AgentTool(
                name='inspect_current_snapshot',
                description=f"唯讀取得目前鎖定脈絡快照「{meta['title']}」的脫敏資料。",
                parameters_schema={'type': 'OBJECT', 'properties': snap_props},
                skeleton=meta['skeleton'],
                title=f"讀取「{meta['title']}」資料",
                handler=_exec_inspect_current_snapshot,
            )
            tools[inspect_snap.name] = inspect_snap

        # Defense-in-depth Taint Isolation assertion
        assert 'propose_game_update' not in tools
        return tools

    if ctx.page_scope in ('game_changelist', 'game_changeform') and ScopePolicy.can_use_game_tools(ctx.user):
        health_props: dict[str, Any] = {
            'filter_status': {
                'type': 'STRING',
                'enum': ['all', 'playable', 'preview', 'missing_asset'],
                'description': '篩選全部、可遊玩、僅預覽或檔案異常遊戲',
            },
        }
        if ctx.page_scope == 'game_changelist':
            health_props['game_id'] = {'type': 'INTEGER', 'description': '選填：指定單一遊戲編號'}

        health_tool = AgentTool(
            name='inspect_game_health',
            description='唯讀診斷遊戲目錄設定、分級一致性與 HTML5 沙盒合約健康度（零會員個資與文字回饋）。',
            parameters_schema={'type': 'OBJECT', 'properties': health_props},
            skeleton='kpi_grid',
            title='診斷遊戲與沙盒健康度',
            handler=_exec_inspect_game_health,
        )
        tools[health_tool.name] = health_tool

        if ScopePolicy.can_propose_game_update(ctx):
            change_props: dict[str, Any] = {
                'title': {'type': 'STRING', 'description': '遊戲名稱（1～120 字）'},
                'en_title': {'type': 'STRING', 'description': '英文名稱（0～120 字）'},
                'category': {'type': 'STRING', 'enum': list(GAME_CATEGORIES), 'description': '遊戲分類'},
                'players': {'type': 'STRING', 'description': '遊玩人數／模式說明'},
                'tags': {'type': 'STRING', 'description': '標籤（逗號或空白分隔，最多 255 字）'},
                'description': {'type': 'STRING', 'description': '遊戲內容介紹'},
                'controls_type': {'type': 'STRING', 'enum': list(CONTROLS_LABELS.keys()), 'description': '操作鍵盤類型'},
                'cover_gradient': {'type': 'STRING', 'description': '安全 CSS linear-gradient/radial-gradient（僅 #HEX 色碼）'},
                'rating_level': {'type': 'INTEGER', 'description': '年齡下限（0、6、12、15、18）'},
                'rating_label': {'type': 'STRING', 'description': '分級標籤（須以 rating_level+ 開頭）'},
                'rating_desc': {'type': 'STRING', 'description': '分級說明文案'},
                'game_file': {
                    'type': 'STRING',
                    'description': '白名單沙盒 HTML 檔名（設為空字串 "" 可切換為僅預覽下架狀態）',
                },
            }
            propose_props: dict[str, Any] = {
                'game_id': {'type': 'INTEGER', 'description': '目標遊戲編號'},
                'changes': {
                    'type': 'OBJECT',
                    'properties': change_props,
                    'description': f"欲修改的受控欄位物件（允許欄位：{', '.join(PROPOSABLE_GAME_FIELDS.keys())}）",
                },
                'reason': {'type': 'STRING', 'description': '本次修改的目的與白話說明'},
            }
            required_fields = ['changes', 'reason']
            if ctx.page_scope == 'game_changelist':
                required_fields.insert(0, 'game_id')

            propose_tool = AgentTool(
                name='propose_game_update',
                description='乾跑驗證並建立「待人工確認」的遊戲欄位變更提案卡片（不會直接寫入資料庫，須由管理員點擊確認套用）。',
                parameters_schema={
                    'type': 'OBJECT',
                    'properties': propose_props,
                    'required': required_fields,
                },
                skeleton='kpi_grid',
                title='建立遊戲變更確認卡',
                handler=_exec_propose_game_update,
            )
            tools[propose_tool.name] = propose_tool

    return tools
