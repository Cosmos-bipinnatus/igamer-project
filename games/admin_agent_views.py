import contextlib
from functools import wraps
import json
import os

from django.db import connections
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from .agent_tools import AgentContext, VIEW_CATALOG
from .ai_gateway import (
    AgentEvent,
    LocalRuleAgentProvider,
    build_agent_provider,
    sanitize_api_key,
    sanitize_history,
)
from .analytics_queries import PHASES, TIME_RANGES


def staff_api_required(view_func):
    """Return 401/403 JSON instead of 302 HTML redirect for admin fetch/SSE APIs."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            return JsonResponse({'ok': False, 'error': '請先登入管理後台'}, status=401)
        if not (user.is_active and user.is_staff):
            return JsonResponse({'ok': False, 'error': '需要管理員權限'}, status=403)
        return view_func(request, *args, **kwargs)
    return _wrapped


def _parse_limited_json(request, max_bytes=32_768):
    if len(request.body or b'') > max_bytes:
        return None, JsonResponse({'ok': False, 'error': '請求內容超過長度上限'}, status=413)
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (UnicodeError, ValueError):
        return None, JsonResponse({'ok': False, 'error': 'JSON 格式錯誤'}, status=400)
    if not isinstance(data, dict):
        return None, JsonResponse({'ok': False, 'error': '請求主體必須為 JSON 物件'}, status=400)
    return data, None


@sensitive_variables('raw_header_key', 'api_key')
def _resolve_request_api_key(request, force_local=False) -> tuple[str, JsonResponse | None]:
    if force_local:
        return '', None
    raw_header_key = request.META.get('HTTP_X_GEMINI_API_KEY', '')
    if raw_header_key.strip():
        header_key = sanitize_api_key(raw_header_key)
        if not header_key:
            return '', JsonResponse(
                {'ok': False, 'error': 'Gemini API Key 格式不正確（僅限 10～256 位英數與可見符號，不可含空白）。'},
                status=400,
            )
        return header_key, None
    return sanitize_api_key(os.environ.get('GEMINI_API_KEY', '')), None


@require_POST
@staff_api_required
@sensitive_variables('api_key')
def agent_nav_api(request):
    """Top Bar Agent 1: Fast site-wide navigation command resolver (non-SSE JSON)."""
    data, err_resp = _parse_limited_json(request, max_bytes=16_384)
    if err_resp:
        return err_resp

    query = data.get('query', '')
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
        return JsonResponse({'ok': False, 'error': '請輸入 1～500 字的導覽需求'}, status=400)

    phase = data.get('phase', 'all')
    time_range = data.get('time_range', 'all')
    ctx = AgentContext(
        user=request.user,
        agent_mode='global_nav',
        phase=phase if phase in PHASES else 'all',
        time_range=time_range if time_range in TIME_RANGES else 'all',
    )

    use_ai = bool(data.get('use_ai', False))
    api_key, key_err = _resolve_request_api_key(request, force_local=not use_ai)
    if key_err:
        return key_err
    provider = (
        build_agent_provider(api_key=api_key)
        if api_key
        else LocalRuleAgentProvider()
    )

    with contextlib.closing(provider.run_stream(ctx, query.strip(), [])) as stream:
        events = [{'event': ev.event, 'data': ev.data} for ev in stream]

    error_ev = next((e['data'] for e in reversed(events) if e['event'] == 'error'), None)
    if error_ev is not None:
        resp = JsonResponse({
            'ok': False,
            'code': error_ev.get('code', 'ERROR'),
            'error': error_ev.get('message', '導覽查詢失敗'),
            'events': events,
        })
        resp['Cache-Control'] = 'no-store'
        return resp

    text_parts = [e['data'].get('text', '') for e in events if e['event'] == 'delta']
    actions = []
    for e in events:
        if e['event'] == 'tool_result':
            actions.extend(e['data'].get('actions') or [])

    done_ev = next((e['data'] for e in reversed(events) if e['event'] == 'done'), {})
    actual_mode = done_ev.get('mode', 'local_rule')
    resp = JsonResponse({
        'ok': True,
        'mode': actual_mode,
        'text': ''.join(text_parts),
        'actions': actions,
        'events': events,
    })
    resp['Cache-Control'] = 'no-store'
    return resp


@require_POST
@staff_api_required
@sensitive_variables('api_key')
def agent_analyze_api(request):
    """Right-pane Agent 2: Strictly scoped current-UI analyzer (SSE or JSON fallback)."""
    data, err_resp = _parse_limited_json(request, max_bytes=32_768)
    if err_resp:
        return err_resp

    message = data.get('message', '')
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 800:
        return JsonResponse({'ok': False, 'error': '請輸入 1～800 字的分析提問'}, status=400)

    active_ctx = data.get('active_context')
    if not isinstance(active_ctx, dict):
        return JsonResponse({'ok': False, 'error': '缺少 active_context 範圍設定'}, status=400)

    view_id = str(active_ctx.get('view_id', '')).strip()
    if view_id not in VIEW_CATALOG:
        return JsonResponse({'ok': False, 'error': '無效的工作台視圖範圍'}, status=400)
    if view_id == 'snap_events' and not request.user.has_perm('games.view_uievent'):
        return JsonResponse({'ok': False, 'error': '需要行為事件檢視權限'}, status=403)
    if view_id == 'snap_feedback' and not request.user.has_perm('games.view_feedback'):
        return JsonResponse({'ok': False, 'error': '需要回饋紀錄檢視權限'}, status=403)

    expected_view_type = VIEW_CATALOG[view_id]['view_type']
    view_type = str(active_ctx.get('view_type', expected_view_type)).strip()
    if view_type != expected_view_type:
        return JsonResponse({'ok': False, 'error': '視圖類型與識別碼不相符'}, status=400)

    phase = str(active_ctx.get('phase', 'all')).strip()
    time_range = str(active_ctx.get('time_range', 'all')).strip()
    ctx = AgentContext(
        user=request.user,
        agent_mode='context_analyst',
        view_type=view_type,
        view_id=view_id,
        phase=phase if phase in PHASES else 'all',
        time_range=time_range if time_range in TIME_RANGES else 'all',
    )

    # Fail-closed context-key binding on history so switching or omitting never leaks prior view data
    req_context_key = str(data.get('context_key', '')).strip()
    history = sanitize_history(data.get('history')) if req_context_key == ctx.context_key else []

    force_local = bool(data.get('force_local', False))
    api_key, key_err = _resolve_request_api_key(request, force_local=force_local)
    if key_err:
        return key_err
    provider = build_agent_provider(api_key=api_key)

    accept = request.headers.get('Accept', '')
    wants_json = 'application/json' in accept and 'text/event-stream' not in accept
    if data.get('stream') is False or wants_json:
        with contextlib.closing(provider.run_stream(ctx, message.strip(), history)) as stream:
            events = [{'event': ev.event, 'data': ev.data} for ev in stream]
        error_ev = next((e['data'] for e in reversed(events) if e['event'] == 'error'), None)
        final_text = ''.join(e['data'].get('text', '') for e in events if e['event'] == 'delta')
        actions = []
        for e in events:
            if e['event'] == 'tool_result':
                actions.extend(e['data'].get('actions') or [])
        payload = {
            'ok': error_ev is None,
            'context_key': ctx.context_key,
            'final_text': final_text,
            'actions': actions,
            'events': events,
        }
        if error_ev is not None:
            payload['code'] = error_ev.get('code', 'ERROR')
            payload['error'] = error_ev.get('message', '分析發生錯誤')
        resp = JsonResponse(payload)
        resp['Cache-Control'] = 'no-store'
        return resp

    def event_stream():
        # Release auth DB connection before waiting on external LLM I/O
        connections.close_all()
        try:
            yield ': init\n\n'
            with contextlib.closing(provider.run_stream(ctx, message.strip(), history)) as stream:
                for ev in stream:
                    yield ev.to_sse()
        except Exception:
            yield AgentEvent('error', {
                'code': 'STREAM_ERROR',
                'message': '串流分析過程中發生非預期錯誤，請稍後再試或改用離線規則模式。',
                'can_fallback_local': True,
            }).to_sse()
        finally:
            connections.close_all()

    resp = StreamingHttpResponse(event_stream(), content_type='text/event-stream; charset=utf-8')
    resp['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    resp['X-Accel-Buffering'] = 'no'
    return resp
