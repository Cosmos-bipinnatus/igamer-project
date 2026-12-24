from dataclasses import dataclass, field
import posixpath
import re
from typing import Any
from urllib.parse import unquote, urlencode, urlsplit

from django.contrib.auth.models import Permission
from django.urls import reverse

from .analytics_queries import PHASES, TIME_RANGES
from .constants import TEST_PHASES
from .models import Game

MAX_SAFE_INT_ID = 2_147_483_647

VIEW_CATALOG = {
    'daily': {
        'view_type': 'chart',
        'title': '每日事件與工作階段趨勢',
        'skeleton': 'chart_preview',
        'keywords': ['每日趨勢', '每日', '每天', '趨勢', '日期', 'daily', '折線'],
    },
    'funnel': {
        'view_type': 'chart',
        'title': '核心任務轉換漏斗',
        'skeleton': 'chart_preview',
        'keywords': ['漏斗', '轉換', '流失', '卡關', '分級關卡', '分級流失', '門檻', 'funnel'],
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
        'keywords': ['遊戲健康度', '遊戲目錄', '健康度', '可遊玩', '預覽', '封面'],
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

EVENT_ANALYTICS_VIEWS = frozenset({'daily', 'funnel', 'types', 'pages', 'duration', 'snap_games'})

ROLE_PERMISSION_MATRIX = {
    'game_manager': (
        ('games', 'view_game'),
        ('games', 'add_game'),
        ('games', 'change_game'),
        ('games', 'view_adminactionproposal'),
    ),
    'ux_analyst': (
        ('games', 'view_analytics'),
        ('games', 'view_uievent'),
        ('games', 'view_feedback'),
        ('games', 'view_game'),
    ),
    'junior_analyst': (
        ('games', 'view_analytics'),
    ),
}

ALLOWED_PAGE_SCOPES = frozenset({'dashboard', 'game_changelist', 'game_changeform', 'other_admin'})
_SAFE_URL_RE = re.compile(r'^/[A-Za-z0-9\-_./?=&%]*\Z')
_FORBIDDEN_ADMIN_RE = re.compile(
    r'^/admin/games/(?:uievent|feedback|adminactionproposal)/(?:add|\d+/delete|\d+/change)(?:/|$)'
)


def parse_bounded_int(raw: Any, min_val: int = 1, max_val: int = MAX_SAFE_INT_ID) -> tuple[int | None, str]:
    """Strictly parse integer IDs (rejects bool, float, non-digits, and out-of-range values).
    Returns (value, err_kind) where err_kind is '', 'type', or 'range'.
    """
    if raw is None or type(raw) is bool or isinstance(raw, float):
        return None, 'type'
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str):
        s = raw.strip()
        if not s or not re.fullmatch(r'-?[0-9]+', s):
            return None, 'type'
        if len(s.lstrip('-')) > 18:
            return None, 'range'
        val = int(s)
    else:
        return None, 'type'
    if not (min_val <= val <= max_val):
        return None, 'range'
    return val, ''


def assign_role_permissions(user, role_name: str):
    """Grant canonical least-privilege permissions for a named role."""
    specs = ROLE_PERMISSION_MATRIX.get(role_name)
    if specs is None:
        raise ValueError(f'Unknown role: {role_name}')
    perms = [
        Permission.objects.get(content_type__app_label=app_label, codename=codename)
        for app_label, codename in specs
    ]
    user.user_permissions.set(perms)


def can_view_event_analytics(user) -> bool:
    """Gate for behavioral UIEvent aggregate charts, KPIs, and game interaction metrics."""
    if not user or not user.is_authenticated or not (user.is_active and user.is_staff):
        return False
    return bool(user.has_perm('games.view_analytics') or user.has_perm('games.view_uievent'))


def can_access_analytics(user) -> bool:
    """Strict least-privilege gate for entering /admin/dashboard/."""
    if not user or not user.is_authenticated or not (user.is_active and user.is_staff):
        return False
    return bool(can_view_event_analytics(user) or user.has_perm('games.view_feedback'))


def resolve_staff_landing_url(user) -> str | None:
    """Return the first authorized admin landing URL for a staff user, or None."""
    if not user or not user.is_authenticated or not (user.is_active and user.is_staff):
        return None
    if can_access_analytics(user):
        return reverse('analytics_dashboard')
    if user.has_perm('games.view_game') or user.has_perm('games.change_game'):
        return reverse('admin:games_game_changelist')
    if user.has_perm('games.view_adminactionproposal'):
        return reverse('admin:games_adminactionproposal_changelist')
    if user.has_perm('games.add_game'):
        return reverse('admin:games_game_add')
    if user.has_perm('games.view_profile') or user.has_perm('games.change_profile'):
        return reverse('admin:games_profile_changelist')
    if user.has_perm('games.add_profile'):
        return reverse('admin:games_profile_add')
    if user.has_perm('auth.view_user') or user.has_perm('auth.change_user'):
        return reverse('admin:auth_user_changelist')
    if user.has_perm('auth.add_user'):
        return reverse('admin:auth_user_add')
    return None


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
    if re.match(r'^/admin/games/(?:uievent|feedback|adminactionproposal)/.+', norm_path):
        if not re.fullmatch(r'/admin/games/(?:uievent|feedback|adminactionproposal)(?:/\d+)?/?', norm_path):
            return False
    return norm_path == '/' or norm_path.startswith('/games/') or norm_path.startswith('/admin/')


def build_dashboard_url(view_id='daily', phase='all', time_range='all') -> str:
    params = {}
    if view_id and view_id in VIEW_CATALOG:
        params['view'] = view_id
    if phase in TEST_PHASES:
        params['phase'] = phase
    if time_range in TIME_RANGES and time_range != 'all':
        params['range'] = time_range
    qs = urlencode(params)
    return f'/admin/dashboard/?{qs}' if qs else '/admin/dashboard/'


@dataclass
class AgentContext:
    user: Any
    page_scope: str = 'other_admin'  # 'dashboard' | 'game_changelist' | 'game_changeform' | 'other_admin'
    view_type: str = ''
    view_id: str = ''
    phase: str = 'all'
    time_range: str = 'all'
    game_id: int | None = None
    spotlight_nonce: str = ''
    is_tainted: bool = False
    ai_mode: str = 'local_rule'
    prefetched_results: dict[str, Any] = field(default_factory=dict)

    @property
    def context_key(self) -> str:
        if self.page_scope == 'dashboard':
            return f'dashboard:{self.view_id}:{self.phase}:{self.time_range}'
        if self.page_scope == 'game_changeform' and self.game_id:
            return f'game_changeform:{self.game_id}'
        if self.page_scope == 'game_changelist':
            return 'game_changelist'
        return 'other_admin'


class ScopePolicy:
    """Centralized RBAC, Scope Enforcement, and Taint Isolation policy engine."""

    @staticmethod
    def allowed_dashboard_views(user) -> list[str]:
        if not can_access_analytics(user):
            return []
        allowed = []
        can_ev_analytics = can_view_event_analytics(user)
        can_fb = user.has_perm('games.view_feedback')
        can_ev = user.has_perm('games.view_uievent')
        for vid in VIEW_CATALOG:
            if vid in EVENT_ANALYTICS_VIEWS and not can_ev_analytics:
                continue
            if vid in ('feedback', 'snap_feedback') and not can_fb:
                continue
            if vid == 'snap_events' and not can_ev:
                continue
            allowed.append(vid)
        return allowed

    @staticmethod
    def allowed_switch_targets(ctx: AgentContext) -> list[str]:
        if ctx.page_scope != 'dashboard':
            return []
        return [vid for vid in ScopePolicy.allowed_dashboard_views(ctx.user) if vid != ctx.view_id]

    @staticmethod
    def can_use_game_tools(user) -> bool:
        return bool(user and (user.has_perm('games.view_game') or user.has_perm('games.change_game')))

    @staticmethod
    def can_propose_game_update(ctx: AgentContext) -> bool:
        """Taint-isolated gate: game mutations can NEVER coexist with untrusted feedback context."""
        if ctx.is_tainted:
            return False
        if ctx.page_scope not in ('game_changelist', 'game_changeform'):
            return False
        return bool(ctx.user and ctx.user.has_perm('games.change_game'))

    @staticmethod
    def build_and_authorize_context(
        user,
        page_context: dict[str, Any] | None,
    ) -> tuple[AgentContext | None, int, str]:
        raw = page_context if isinstance(page_context, dict) else {}
        page_scope = str(raw.get('page_scope') or 'other_admin').strip()
        if page_scope not in ALLOWED_PAGE_SCOPES:
            return None, 400, '無效的頁面範圍（page_scope）'

        phase = str(raw.get('phase', 'all')).strip()
        time_range = str(raw.get('time_range', 'all')).strip()
        safe_phase = phase if phase in PHASES else 'all'
        safe_range = time_range if time_range in TIME_RANGES else 'all'

        if page_scope == 'dashboard':
            if not can_access_analytics(user):
                return None, 403, '需要營運分析檢視權限（games.view_analytics）'
            view_id = str(raw.get('view_id', '')).strip()
            if view_id not in VIEW_CATALOG:
                return None, 400, '無效的工作台視圖範圍'
            if view_id in EVENT_ANALYTICS_VIEWS and not can_view_event_analytics(user):
                return None, 403, '需要營運分析或行為事件檢視權限'
            if view_id == 'snap_events' and not user.has_perm('games.view_uievent'):
                return None, 403, '需要行為事件檢視權限'
            if view_id in ('feedback', 'snap_feedback') and not user.has_perm('games.view_feedback'):
                return None, 403, '需要回饋紀錄檢視權限'
            expected_view_type = VIEW_CATALOG[view_id]['view_type']
            req_view_type = str(raw.get('view_type', expected_view_type)).strip()
            if req_view_type != expected_view_type:
                return None, 400, '視圖類型與識別碼不相符'
            ctx = AgentContext(
                user=user,
                page_scope='dashboard',
                view_type=expected_view_type,
                view_id=view_id,
                phase=safe_phase,
                time_range=safe_range,
                is_tainted=(view_id == 'snap_feedback'),
            )
            return ctx, 200, ''

        if page_scope == 'game_changelist':
            if not ScopePolicy.can_use_game_tools(user):
                return None, 403, '需要遊戲檢視或編輯權限'
            return AgentContext(
                user=user,
                page_scope='game_changelist',
                phase=safe_phase,
                time_range=safe_range,
            ), 200, ''

        if page_scope == 'game_changeform':
            if not ScopePolicy.can_use_game_tools(user):
                return None, 403, '需要遊戲檢視或編輯權限'
            gid, err_kind = parse_bounded_int(raw.get('game_id'))
            if err_kind == 'type':
                return None, 400, '目標遊戲 ID 必須為正整數'
            if err_kind == 'range' or gid is None or not Game.objects.filter(pk=gid).exists():
                return None, 404, '找不到指定的遊戲資料'
            return AgentContext(
                user=user,
                page_scope='game_changeform',
                game_id=gid,
                phase=safe_phase,
                time_range=safe_range,
            ), 200, ''

        # other_admin: nav-only scope (zero PII / form access)
        return AgentContext(
            user=user,
            page_scope='other_admin',
            phase=safe_phase,
            time_range=safe_range,
        ), 200, ''

    @staticmethod
    def get_allowed_nav_routes(user) -> list[dict[str, Any]]:
        """Build strictly permission-filtered allowlist of internal navigation destinations."""
        routes: list[dict[str, Any]] = []

        if can_view_event_analytics(user):
            routes.extend([
                {
                    'id': 'dash_home',
                    'title': '行為分析與 AI 工作台',
                    'subtitle': '進入統計圖表與介面分析工作台',
                    'url': '/admin/dashboard/',
                    'category': 'dashboard',
                    'keywords': ['dashboard', '儀表板', '統計', '分析', '工作台', '首頁', '後台首頁', '總覽', 'admin', '營運分析'],
                },
                {
                    'id': 'dash_funnel',
                    'title': '核心任務轉換漏斗圖',
                    'subtitle': '查看首頁 → 詳情 → 分級 → 遊玩流失關卡',
                    'url': build_dashboard_url('funnel'),
                    'category': 'chart',
                    'keywords': ['漏斗', '轉換', '流失', '分級關卡', 'funnel'],
                },
                {
                    'id': 'dash_daily',
                    'title': '每日事件與工作階段趨勢',
                    'subtitle': '查看每日測試量與工作階段變化',
                    'url': build_dashboard_url('daily'),
                    'category': 'chart',
                    'keywords': ['每日', '趨勢', '折線', 'daily'],
                },
                {
                    'id': 'dash_types',
                    'title': '事件類型排行圖',
                    'subtitle': '檢查點擊、搜尋與表單驗證失敗占比',
                    'url': build_dashboard_url('types'),
                    'category': 'chart',
                    'keywords': ['事件類型', '排行', '表單', '搜尋', 'types'],
                },
                {
                    'id': 'dash_duration',
                    'title': '各頁面可見停留秒數',
                    'subtitle': '比較平均值與中位數停留時間',
                    'url': build_dashboard_url('duration'),
                    'category': 'chart',
                    'keywords': ['停留', '秒數', '時間', 'duration'],
                },
                {
                    'id': 'dash_games',
                    'title': '遊戲目錄健康度快照',
                    'subtitle': '檢視可遊玩狀態與遊戲互動熱度',
                    'url': build_dashboard_url('snap_games'),
                    'category': 'snapshot',
                    'keywords': ['健康度', '快照', '遊戲熱度'],
                },
            ])

        if user.has_perm('games.view_feedback'):
            routes.append({
                'id': 'dash_feedback',
                'title': '各頁面回饋統計與評論審閱',
                'subtitle': '檢視按讚／倒讚分布與文字建議',
                'url': build_dashboard_url('snap_feedback'),
                'category': 'chart',
                'keywords': ['回饋', '倒讚', '按讚', '評論', '意見', '負評', '營運分析'],
            })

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
        if user.has_perm('games.view_adminactionproposal'):
            routes.append({
                'id': 'audit_proposals',
                'title': 'AI 遊戲變更稽核紀錄（唯讀）',
                'subtitle': '查閱歷史 AI 提案、人工確認與變更前後快照',
                'url': '/admin/games/adminactionproposal/',
                'category': 'audit',
                'keywords': ['ai 稽核', '提案紀錄', '變更稽核', 'proposal', '稽核紀錄'],
            })
        if user.has_perm('games.view_profile') or user.has_perm('games.change_profile'):
            routes.append({
                'id': 'crud_profiles',
                'title': '會員檔案管理 (Profile)',
                'subtitle': '檢視會員出生日期與年齡分級資格',
                'url': '/admin/games/profile/',
                'category': 'crud',
                'keywords': ['會員', '生日', '年齡', 'profile'],
            })
        if user.has_perm('auth.view_user') or user.has_perm('auth.change_user'):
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

        routes.append({
            'id': 'front_home',
            'title': 'i-Gamer 前台首頁',
            'subtitle': '前往玩家前台測試探索與行為追蹤',
            'url': '/',
            'category': 'frontend',
            'keywords': ['前台', '網站', '首頁', '玩家', '測試面板'],
        })

        return [r for r in routes if is_safe_internal_url(r['url'])]
