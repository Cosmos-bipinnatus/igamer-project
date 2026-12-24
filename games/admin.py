import json

from django import forms
from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html

from .analytics_queries import (
    EVENT_LABELS,
    LABELS,
    PHASE_LABELS,
    get_game_health,
    summarize_event_data,
)
from .constants import ALLOWED_GAME_FILES, CONTROLS_LABELS, sanitize_gradient
from .game_proposals import PROPOSABLE_GAME_FIELDS
from .models import AdminActionProposal, Feedback, Game, Profile, UIEvent

admin.site.site_header = 'i-Gamer 管理後台'
admin.site.site_title = 'i-Gamer Admin'
admin.site.index_title = '營運與資料管理中控'


class PlayableGameFilter(admin.SimpleListFilter):
    title = '遊玩狀態'
    parameter_name = 'playable'

    def lookups(self, request, model_admin):
        return (
            ('playable', '可遊玩（白名單）'),
            ('preview', '僅預覽'),
        )

    def queryset(self, request, queryset):
        if self.value() == 'playable':
            return queryset.filter(game_file__in=ALLOWED_GAME_FILES)
        if self.value() == 'preview':
            return queryset.exclude(game_file__in=ALLOWED_GAME_FILES)
        return queryset


class GameAdminForm(forms.ModelForm):
    class Meta:
        model = Game
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'game_file' in self.fields:
            choices = [('', '— 僅預覽展示（不掛載 HTML5 檔案）—')] + [
                (fname, fname) for fname in sorted(ALLOWED_GAME_FILES)
            ]
            current = (self.instance.game_file or '').strip() if self.instance and self.instance.pk else ''
            if current and current not in ALLOWED_GAME_FILES:
                choices.append((current, f'⚠️ {current}（未列白名單）'))
            self.fields['game_file'].widget = forms.Select(choices=choices)


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    form = GameAdminForm
    list_display = (
        'cover_swatch',
        'title',
        'category',
        'rating_badge',
        'score_display',
        'playable_badge',
        'controls_label',
    )
    list_display_links = ('cover_swatch', 'title')
    search_fields = ('title', 'en_title', 'tags', 'category')
    list_filter = ('category', 'rating_level', PlayableGameFilter)
    ordering = ('-score', 'id')
    list_per_page = 20
    readonly_fields = ('cover_preview_large',)

    fieldsets = (
        ('基本資訊', {
            'fields': ('title', 'en_title', 'category', 'score', 'players', 'tags', 'description'),
        }),
        ('年齡分級與安全權限', {
            'fields': ('rating_level', 'rating_label', 'rating_desc'),
            'description': '年齡下限 >= 12 會自動啟用三層年齡防護（前端分流引導、API 預檢與伺服器硬攔截）。',
        }),
        ('視覺封面與操作指引', {
            'fields': ('cover_gradient', 'cover_preview_large', 'controls_type'),
            'description': 'controls_type 支援值：SINGLE_WASD、DUAL_KEYBOARD、PUZZLE_SLIDE。',
        }),
        ('遊戲沙盒檔案掛載', {
            'fields': ('game_file',),
            'description': '清單由 games_assets/catalog.json 經五重安全驗證動態載入並以 sandbox="allow-scripts" 隔離執行；留空則為僅預覽展示模式。',
        }),
    )

    @admin.display(description='封面')
    def cover_swatch(self, obj):
        grad = sanitize_gradient(obj.cover_gradient)
        return format_html(
            '<span class="ig-cover-swatch" style="background: {};" title="{}"></span>',
            grad,
            obj.title,
        )

    @admin.display(description='封面預覽')
    def cover_preview_large(self, obj):
        grad = sanitize_gradient(obj.cover_gradient)
        return format_html(
            '<div class="ig-cover-preview-lg" style="background: {};">{}</div>',
            grad,
            obj.title or '遊戲封面預覽',
        )

    @admin.display(description='分級', ordering='rating_level')
    def rating_badge(self, obj):
        if obj.rating_level >= 18:
            tone = 'red'
        elif obj.rating_level >= 12:
            tone = 'amber'
        else:
            tone = 'green'
        return format_html(
            '<span class="ig-badge ig-badge--{}">{}</span>',
            tone,
            obj.rating_label,
        )

    @admin.display(description='評分', ordering='score')
    def score_display(self, obj):
        return format_html('<span class="ig-score-text">★ {}</span>', obj.score)

    @admin.display(description='沙盒狀態', ordering='game_file')
    def playable_badge(self, obj):
        status, label = get_game_health(obj.game_file)
        if status == 'preview':
            return format_html('<span class="ig-badge ig-badge--slate">{}</span>', label)
        if status == 'playable':
            return format_html('<span class="ig-badge ig-badge--green">{} · {}</span>', label, obj.game_file)
        return format_html('<span class="ig-badge ig-badge--red">{} · {}</span>', label, obj.game_file)

    @admin.display(description='操作方式', ordering='controls_type')
    def controls_label(self, obj):
        return CONTROLS_LABELS.get(obj.controls_type, obj.controls_type)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('username_display', 'birthdate', 'current_age', 'access_tier_badge')
    list_display_links = ('username_display',)
    list_select_related = ('user',)
    search_fields = ('user__username', 'user__email')
    readonly_fields = ('current_age', 'access_tier_badge')
    autocomplete_fields = ('user',)
    ordering = ('-birthdate',)
    list_per_page = 30

    def get_fields(self, request, obj=None):
        if obj is not None and not request.user.has_perm('auth.view_user'):
            return ('username_display', 'birthdate', 'current_age', 'access_tier_badge')
        return ('user', 'birthdate', 'current_age', 'access_tier_badge')

    def get_readonly_fields(self, request, obj=None):
        ro = list(super().get_readonly_fields(request, obj))
        if obj is not None and not request.user.has_perm('auth.view_user') and 'username_display' not in ro:
            ro.append('username_display')
        return ro

    @admin.display(description='會員帳號', ordering='user__username')
    def username_display(self, obj):
        return obj.user.username if obj and obj.user_id else '—'

    @admin.display(description='目前實歲', ordering='-birthdate')
    def current_age(self, obj):
        return f'{obj.age} 歲' if obj else '0 歲'

    @admin.display(description='分級資格', ordering='-birthdate')
    def access_tier_badge(self, obj):
        years = obj.age if obj else 0
        if years >= 18:
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'green', '18+ 全開放')
        if years >= 12:
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'amber', '12+ 輔12級')
        return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'slate', '未滿 12 歲（普遍/保護級）')


class ReadOnlyAdmin(admin.ModelAdmin):
    actions = None

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(UIEvent)
class UIEventAdmin(ReadOnlyAdmin):
    list_display = (
        'occurred_short',
        'event_type_badge',
        'page_label',
        'target_display',
        'data_summary_display',
        'phase_badge',
        'session_short',
    )
    list_filter = ('event_type', 'page_id', 'occurred_at', 'test_phase')
    search_fields = ('event_id', 'session_id', 'target_id')
    date_hierarchy = 'occurred_at'
    ordering = ('-occurred_at',)
    list_per_page = 50

    fieldsets = (
        ('事件識別與測試階段（唯讀稽核）', {
            'fields': ('event_id', 'session_id', 'seq', 'test_phase', 'ui_version', 'occurred_at', 'created_at'),
        }),
        ('互動上下文', {
            'fields': ('event_type', 'page_id', 'target_id'),
        }),
        ('附加統計資料（JSON）', {
            'fields': ('formatted_data',),
        }),
    )

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields] + ['formatted_data']

    @admin.display(description='發生時間', ordering='occurred_at')
    def occurred_short(self, obj):
        return timezone.localtime(obj.occurred_at).strftime('%Y-%m-%d %H:%M:%S')

    @admin.display(description='事件類型', ordering='event_type')
    def event_type_badge(self, obj):
        label = EVENT_LABELS.get(obj.event_type, obj.event_type)
        tone = 'red' if obj.event_type == 'form_invalid' else ('green' if obj.event_type == 'form_validated' else 'sky')
        return format_html('<span class="ig-badge ig-badge--{}">{}</span>', tone, label)

    @admin.display(description='頁面', ordering='page_id')
    def page_label(self, obj):
        return LABELS.get(obj.page_id, obj.page_id)

    @admin.display(description='目標元件', ordering='target_id')
    def target_display(self, obj):
        return obj.target_id or '—'

    @admin.display(description='附帶摘要')
    def data_summary_display(self, obj):
        return summarize_event_data(obj.event_type, obj.data)

    @admin.display(description='測試階段', ordering='test_phase')
    def phase_badge(self, obj):
        if obj.test_phase == 'live':
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'green', PHASE_LABELS['live'])
        if obj.test_phase == 'peer_test':
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'sky', PHASE_LABELS['peer_test'])
        if obj.test_phase == 'self_test':
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'amber', PHASE_LABELS['self_test'])
        return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'slate', '未標記')

    @admin.display(description='工作階段', ordering='session_id')
    def session_short(self, obj):
        sid = obj.session_id or ''
        short = f'{sid[:8]}…' if len(sid) > 8 else (sid or '—')
        return format_html('<code title="{}">{}</code>', sid, short)

    @admin.display(description='格式化 JSON 內容')
    def formatted_data(self, obj):
        pretty = json.dumps(obj.data or {}, indent=2, ensure_ascii=False)
        return format_html('<pre class="ig-json-view">{}</pre>', pretty)


@admin.register(Feedback)
class FeedbackAdmin(ReadOnlyAdmin):
    list_display = ('id', 'created_short', 'phase_badge', 'page_label', 'game_id_display', 'rating_badge', 'comment_preview')
    list_filter = ('page_id', 'rating', 'test_phase', 'created_at')
    search_fields = ('page_id', 'comment')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)
    list_per_page = 30

    @admin.display(description='提交時間', ordering='created_at')
    def created_short(self, obj):
        return timezone.localtime(obj.created_at).strftime('%Y-%m-%d %H:%M')

    @admin.display(description='測試階段', ordering='test_phase')
    def phase_badge(self, obj):
        if obj.test_phase == 'live':
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'green', PHASE_LABELS['live'])
        if obj.test_phase == 'peer_test':
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'sky', PHASE_LABELS['peer_test'])
        if obj.test_phase == 'self_test':
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'amber', PHASE_LABELS['self_test'])
        return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'slate', '未標記')

    @admin.display(description='頁面', ordering='page_id')
    def page_label(self, obj):
        return LABELS.get(obj.page_id, obj.page_id)

    @admin.display(description='關聯遊戲', ordering='game_id')
    def game_id_display(self, obj):
        return f'#{obj.game_id}' if obj.game_id else '—'

    @admin.display(description='評價', ordering='rating')
    def rating_badge(self, obj):
        if obj.rating == 'like':
            return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'green', '👍 按讚')
        return format_html('<span class="ig-badge ig-badge--{}">{}</span>', 'red', '👎 倒讚')

    @admin.display(description='意見摘要')
    def comment_preview(self, obj):
        text = (obj.comment or '').strip()
        return f'{text[:75]}…' if len(text) > 75 else text


@admin.register(AdminActionProposal)
class AdminActionProposalAdmin(ReadOnlyAdmin):
    list_display = (
        'id',
        'created_short',
        'game_title_snapshot',
        'proposer_display',
        'risk_badge',
        'status_badge',
        'changed_fields_summary',
    )
    list_select_related = ('proposed_by',)
    list_filter = ('status', 'risk_level', 'created_at')
    search_fields = ('game_title_snapshot', 'reason', 'proposed_by__username', 'audit_note')
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)
    list_per_page = 30

    fieldsets = (
        ('提案識別與稽核狀態（唯讀）', {
            'fields': (
                'game_display',
                'game_title_snapshot',
                'proposer_display',
                'status_badge',
                'risk_level',
                'ai_mode',
                'reason',
                'audit_note',
                'created_at',
                'expires_at',
                'resolved_at',
                'base_hash',
            ),
        }),
        ('變更欄位與前後快照（JSON）', {
            'fields': (
                'formatted_proposed_changes',
                'formatted_before_snapshot',
                'formatted_after_snapshot',
            ),
        }),
    )

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields] + [
            'game_display',
            'proposer_display',
            'status_badge',
            'formatted_proposed_changes',
            'formatted_before_snapshot',
            'formatted_after_snapshot',
        ]

    @admin.display(description='目標遊戲')
    def game_display(self, obj):
        if obj.game_id:
            return f'#{obj.game_id} {obj.game_title_snapshot}'
        return f'{obj.game_title_snapshot}（已刪除）'

    @admin.display(description='提案管理員', ordering='proposed_by__username')
    def proposer_display(self, obj):
        return obj.proposed_by.get_username() if obj.proposed_by_id else '—'

    @admin.display(description='建立時間', ordering='created_at')
    def created_short(self, obj):
        return timezone.localtime(obj.created_at).strftime('%Y-%m-%d %H:%M')

    @admin.display(description='風險等級', ordering='risk_level')
    def risk_badge(self, obj):
        tone = 'red' if obj.risk_level == 'elevated' else 'sky'
        return format_html('<span class="ig-badge ig-badge--{}">{}</span>', tone, obj.get_risk_level_display())

    @admin.display(description='處理狀態', ordering='status')
    def status_badge(self, obj):
        effective_status = obj.status
        label = obj.get_status_display()
        if effective_status == 'pending' and obj.expires_at and timezone.now() > obj.expires_at:
            effective_status = 'expired'
            label = '已逾時失效'
        tone_map = {
            'pending': 'amber',
            'committed': 'green',
            'rejected': 'slate',
            'expired': 'slate',
            'conflict': 'red',
        }
        tone = tone_map.get(effective_status, 'slate')
        return format_html('<span class="ig-badge ig-badge--{}">{}</span>', tone, label)

    @admin.display(description='變更欄位')
    def changed_fields_summary(self, obj):
        keys = list((obj.proposed_changes or {}).keys())
        if not keys:
            return '—'
        return '、'.join(PROPOSABLE_GAME_FIELDS.get(k, k) for k in keys)

    @admin.display(description='提議變更內容')
    def formatted_proposed_changes(self, obj):
        pretty = json.dumps(obj.proposed_changes or {}, indent=2, ensure_ascii=False)
        return format_html('<pre class="ig-json-view">{}</pre>', pretty)

    @admin.display(description='變更前完整快照')
    def formatted_before_snapshot(self, obj):
        pretty = json.dumps(obj.before_snapshot or {}, indent=2, ensure_ascii=False)
        return format_html('<pre class="ig-json-view">{}</pre>', pretty)

    @admin.display(description='變更後完整快照')
    def formatted_after_snapshot(self, obj):
        pretty = json.dumps(obj.after_snapshot or {}, indent=2, ensure_ascii=False)
        return format_html('<pre class="ig-json-view">{}</pre>', pretty)
