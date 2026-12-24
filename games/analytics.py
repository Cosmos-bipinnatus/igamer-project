import csv
from datetime import timedelta
import io
import re

from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from .agent_policy import (
    EVENT_ANALYTICS_VIEWS,
    VIEW_CATALOG,
    can_access_analytics,
    can_view_event_analytics,
    resolve_staff_landing_url,
)
from .ai_gateway import get_ai_ui_config
from .analytics_queries import (
    EVENTS,
    LABELS,
    PAGES,
    PHASE_LABELS,
    _filtered_querysets,
    build_dashboard_payload,
    mask_pii,
    safe_csv_cell,
)
from .constants import GAME_CATEGORIES, TEST_PHASES
from .models import Feedback, UIEvent
from .views import get_client_ip, is_rate_limited, parse_json_or_error

_ALLOWED_EVENT_PHASES = {'', *TEST_PHASES}
_ALLOWED_CATEGORIES = {'全部', *GAME_CATEGORIES}
_ALLOWED_ENUM_DATA = {
    'reason': {'hidden', 'pagehide', 'stop', 'export', 'phase_change', 'auth_change'},
    'field': {'auth', 'feedback'},
    'mode': {'login', 'register'},
    'rating': {'like', 'dislike'},
    'sort': {'score', 'rating'},
    'category': _ALLOWED_CATEGORIES,
}
_MAX_VISIBLE_MS = 14_400_000  # 4 hours max per single visible segment


def error(message, status=400):
    return JsonResponse({'success': False, 'error': message}, status=status)


def short_id(value, max_len=100):
    return isinstance(value, str) and len(value) <= max_len and bool(re.fullmatch(r'[A-Za-z0-9_\-]*', value))


@require_POST
def receive_event(request):
    ip = get_client_ip(request)
    if is_rate_limited(f'rl:evt:ip:{ip}', limit=300, window_sec=60):
        return error('請求過於頻繁，請稍後再試', status=429)
    item, err = parse_json_or_error(
        request,
        max_bytes=4096,
        error_payload=lambda ok, msg: {'success': ok, 'error': msg},
    )
    if err is not None:
        return err
    if not isinstance(item, dict):
        return error('JSON 格式錯誤')
    if any(k not in item for k in ('event_id', 'session_id', 'seq', 'event_type', 'page_id', 'occurred_at')):
        return error('缺少必填欄位')
    for key in ('event_id', 'session_id'):
        if not item[key] or not short_id(item[key]):
            return error('識別碼錯誤')
    if type(item['seq']) is not int or not 1 <= item['seq'] <= 2147483647:
        return error('seq 格式錯誤')
    if not isinstance(item['event_type'], str) or item['event_type'] not in EVENTS or not isinstance(item['page_id'], str) or item['page_id'] not in PAGES:
        return error('事件或頁面錯誤')
    try:
        dt = parse_datetime(item['occurred_at'])
        if dt is None or timezone.is_naive(dt):
            return error('時間須包含時區')
    except (TypeError, ValueError, OverflowError):
        return error('時間格式錯誤')
    now = timezone.now()
    if dt < now - timedelta(days=30) or dt > now + timedelta(minutes=5):
        return error('事件時間超出合理範圍')
    for key, limit in [('target_id', 100), ('ui_version', 50), ('test_phase', 50)]:
        if not short_id(item.get(key, ''), limit):
            return error('附加識別欄位格式錯誤')
    test_phase = item.get('test_phase', '')
    if test_phase not in _ALLOWED_EVENT_PHASES:
        return error('test_phase 值不合法')
    raw = item.get('data', {})
    if not isinstance(raw, dict):
        return error('data 必須是物件')
    data = {}
    for key in ('game_id', 'keyword_length', 'result_count', 'visible_ms'):
        if key in raw:
            value = raw[key]
            min_val = 1 if key == 'game_id' else 0
            max_val = _MAX_VISIBLE_MS if key == 'visible_ms' else 2147483647
            if type(value) is not int or not min_val <= value <= max_val:
                return error('數值格式錯誤')
            data[key] = value
    for key, allowed_vals in _ALLOWED_ENUM_DATA.items():
        if key in raw:
            val = raw[key]
            if not isinstance(val, str) or val not in allowed_vals:
                return error(f'欄位 {key} 值不合法')
            data[key] = val
    if item['event_type'] == 'page_duration' and ('visible_ms' not in data or data['visible_ms'] <= 0):
        return error('缺少有效 visible_ms')
    event, created = UIEvent.objects.get_or_create(
        event_id=item['event_id'],
        defaults={
            'session_id': item['session_id'],
            'seq': item['seq'],
            'event_type': item['event_type'],
            'page_id': item['page_id'],
            'occurred_at': dt,
            'target_id': item.get('target_id', ''),
            'ui_version': item.get('ui_version', ''),
            'test_phase': test_phase,
            'data': data,
        },
    )
    if not created and (
        event.session_id != item['session_id']
        or event.seq != item['seq']
        or event.event_type != item['event_type']
        or event.page_id != item['page_id']
        or event.occurred_at != dt
        or event.data != data
        or event.target_id != item.get('target_id', '')
        or event.ui_version != item.get('ui_version', '')
        or event.test_phase != test_phase
    ):
        return JsonResponse({'success': False, 'error': 'event_id 衝突'}, status=409)
    return JsonResponse({'success': True, 'id': event.pk, 'event_id': event.event_id, 'duplicate': not created})


@require_POST
def receive_feedback(request):
    ip = get_client_ip(request)
    if is_rate_limited(f'rl:fb:ip:{ip}', limit=30, window_sec=60):
        return error('回饋送出過於頻繁，請稍後再試', status=429)
    item, err = parse_json_or_error(
        request,
        max_bytes=8192,
        error_payload=lambda ok, msg: {'success': ok, 'error': msg},
    )
    if err is not None:
        return err
    if not isinstance(item, dict):
        return error('JSON 格式錯誤')
    page, rating, comment = item.get('page_id'), item.get('rating'), item.get('comment')
    if not isinstance(page, str) or page not in PAGES or rating not in ('like', 'dislike'):
        return error('請選擇有效頁面及評價')
    if not isinstance(comment, str) or '\x00' in comment or not 1 <= len(comment.strip()) <= 2000:
        return error('請填寫 1～2000 字有效意見（不可含控制字元）')
    raw_phase = item.get('test_phase', '')
    if not isinstance(raw_phase, str) or raw_phase not in _ALLOWED_EVENT_PHASES:
        return error('test_phase 值不合法')
    raw_game_id = item.get('game_id', None)
    game_id = None
    if raw_game_id is not None:
        if type(raw_game_id) is not int or not 1 <= raw_game_id <= 2147483647:
            return error('game_id 格式錯誤')
        game_id = raw_game_id
    feedback = Feedback.objects.create(
        page_id=page,
        rating=rating,
        comment=comment.strip(),
        test_phase=raw_phase,
        game_id=game_id,
    )
    return JsonResponse({'success': True, 'id': feedback.pk})


@staff_member_required
@ensure_csrf_cookie
def admin_index_redirect(request):
    landing_url = resolve_staff_landing_url(request.user)
    if landing_url:
        return redirect(landing_url)
    return HttpResponse('您的員工帳號尚未獲授後台模組檢視權限，請聯絡超級管理員。', status=403)


@staff_member_required
@require_GET
def export_feedback_csv(request):
    """Export full filtered, PII-masked feedback dataset as UTF-8 BOM CSV."""
    if not request.user.has_perm('games.view_feedback'):
        return HttpResponse('需要回饋檢視權限', status=403)
    phase = request.GET.get('phase', 'all')
    time_range = request.GET.get('range', 'all')
    rating = request.GET.get('rating', 'all')
    page_filter = request.GET.get('page', 'all')

    safe_phase, safe_range, _, feedback = _filtered_querysets(phase, time_range)
    if rating in ('like', 'dislike'):
        feedback = feedback.filter(rating=rating)
    if page_filter in PAGES:
        feedback = feedback.filter(page_id=page_filter)

    buf = io.StringIO()
    buf.write('\ufeff')
    writer = csv.writer(buf, lineterminator='\r\n')
    writer.writerow(['編號', '提交時間', '測試階段', '頁面', '關聯遊戲ID', '評價', '具體意見（去識別化）'])

    for fb in feedback.order_by('-created_at').iterator(chunk_size=1000):
        created_str = timezone.localtime(fb.created_at).strftime('%Y-%m-%d %H:%M')
        phase_str = PHASE_LABELS.get(fb.test_phase, fb.test_phase or '未標記')
        page_str = LABELS.get(fb.page_id, fb.page_id)
        rating_str = '按讚' if fb.rating == 'like' else '倒讚'
        masked = mask_pii(fb.comment, max_len=None)
        writer.writerow([
            safe_csv_cell(fb.id),
            safe_csv_cell(created_str),
            safe_csv_cell(phase_str),
            safe_csv_cell(page_str),
            safe_csv_cell(fb.game_id if fb.game_id is not None else ''),
            safe_csv_cell(rating_str),
            safe_csv_cell(masked),
        ])

    filename = f'igamer-feedback-{safe_phase}-{safe_range}.csv'
    resp = HttpResponse(buf.getvalue(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    resp['Cache-Control'] = 'no-store'
    return resp


@staff_member_required
def dashboard(request):
    if not can_access_analytics(request.user):
        return HttpResponse('需要營運分析檢視權限（games.view_analytics）', status=403)

    phase = request.GET.get('phase', 'all')
    time_range = request.GET.get('range', 'all')
    requested_view = request.GET.get('view', 'daily')
    initial_view = requested_view if requested_view in VIEW_CATALOG else 'daily'

    can_view_event_metrics = can_view_event_analytics(request.user)
    can_view_feedback = request.user.has_perm('games.view_feedback')
    can_view_uievent = request.user.has_perm('games.view_uievent')
    can_edit_game = request.user.has_perm('games.change_game')

    default_view = 'daily' if can_view_event_metrics else 'feedback'
    if not can_view_event_metrics and initial_view in EVENT_ANALYTICS_VIEWS:
        initial_view = default_view
    if not can_view_uievent and initial_view == 'snap_events':
        initial_view = default_view
    if not can_view_feedback and initial_view in ('feedback', 'snap_feedback'):
        initial_view = default_view

    payload = build_dashboard_payload(
        phase=phase,
        time_range=time_range,
        include_feedback=can_view_feedback,
        include_events_snapshot=can_view_uievent,
        include_event_analytics=can_view_event_metrics,
    )
    ai_config = get_ai_ui_config()

    return render(
        request,
        'admin/dashboard.html',
        {
            **admin.site.each_context(request),
            'title': 'i-Gamer 行為分析與 AI 工作台',
            'is_nav_sidebar_enabled': False,
            'initial_view': initial_view,
            'ai_config': ai_config,
            'view_catalog': VIEW_CATALOG,
            'can_view_event_analytics': can_view_event_metrics,
            'can_view_feedback': can_view_feedback,
            'can_view_uievent': can_view_uievent,
            'can_edit_game': can_edit_game,
            **payload,
        },
    )
