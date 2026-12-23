import contextlib
from functools import wraps
import os

from django.db import connections
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from .agent_policy import ScopePolicy, parse_bounded_int, resolve_staff_landing_url
from .ai_gateway import (
    AgentEvent,
    run_agent_chat_stream,
    sanitize_api_key,
    sanitize_history,
)
from .game_proposals import commit_game_proposal, reject_game_proposal
from .views import is_rate_limited, parse_json_or_error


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


@sensitive_variables('raw_header_key', 'api_key')
def _resolve_request_api_key(request, force_local=False) -> tuple[str, JsonResponse | None]:
    if force_local:
        return '', None
    if 'HTTP_X_GEMINI_API_KEY' in request.META:
        raw_header_key = request.META.get('HTTP_X_GEMINI_API_KEY', '')
        if raw_header_key != '':
            if raw_header_key != raw_header_key.strip() or not sanitize_api_key(raw_header_key):
                return '', JsonResponse(
                    {'ok': False, 'error': 'Gemini API Key 格式不正確（僅限 10～256 位英數與可見符號，不可含空白或換行）。'},
                    status=400,
                )
            return raw_header_key, None
    return sanitize_api_key(os.environ.get('GEMINI_API_KEY', '')), None


@require_POST
@staff_api_required
@sensitive_variables('api_key')
def agent_chat_api(request):
    """Unified Admin AI Router (Fast-Path Nav, Scoped Analytics, Game Health & Controlled Proposals)."""
    if resolve_staff_landing_url(request.user) is None:
        return JsonResponse({'ok': False, 'error': '您的員工帳號尚未獲授任何後台模組權限'}, status=403)

    if is_rate_limited(f'rl:agent:u:{request.user.pk}', limit=45, window_sec=60):
        return JsonResponse({'ok': False, 'error': 'AI 請求過於頻繁，請稍候再試'}, status=429)

    data, err_resp = parse_json_or_error(
        request,
        max_bytes=32_768,
        error_payload=lambda ok, msg: {'ok': ok, 'error': msg},
        require_dict=True,
    )
    if err_resp:
        return err_resp

    raw_message = data.get('message', '')
    if not isinstance(raw_message, str) or '\x00' in raw_message or not 1 <= len(raw_message.strip()) <= 800:
        return JsonResponse({'ok': False, 'error': '請輸入 1～800 字的有效提問或指令'}, status=400)
    message = raw_message.strip()

    page_ctx = data.get('page_context')
    if page_ctx is not None and not isinstance(page_ctx, dict):
        return JsonResponse({'ok': False, 'error': 'page_context 必須為 JSON 物件'}, status=400)

    ctx, status_code, err_msg = ScopePolicy.build_and_authorize_context(request.user, page_ctx)
    if ctx is None:
        return JsonResponse({'ok': False, 'error': err_msg}, status=status_code)

    # Fail-closed context-key binding on history so switching scopes/views never leaks prior data or taint
    req_context_key = str(data.get('context_key', '')).strip()
    history = sanitize_history(data.get('history')) if req_context_key == ctx.context_key else []

    force_local = bool(data.get('force_local', False))
    api_key, key_err = _resolve_request_api_key(request, force_local=force_local)
    if key_err:
        return key_err

    accept = request.headers.get('Accept', '')
    wants_json = 'application/json' in accept and 'text/event-stream' not in accept
    if data.get('stream') is False or wants_json:
        connections.close_all()
        try:
            with contextlib.closing(
                run_agent_chat_stream(ctx, message, history, api_key=api_key, force_local=force_local)
            ) as stream:
                events = [{'event': ev.event, 'data': ev.data} for ev in stream]
        finally:
            connections.close_all()

        error_ev = next((e['data'] for e in reversed(events) if e['event'] == 'error'), None)
        done_ev = next((e['data'] for e in reversed(events) if e['event'] == 'done'), {})
        final_text = ''.join(e['data'].get('text', '') for e in events if e['event'] == 'delta')
        actions = []
        cards = []
        proposals = []
        for e in events:
            if e['event'] == 'tool_result':
                actions.extend(e['data'].get('actions') or [])
                card = e['data'].get('card')
                if isinstance(card, dict):
                    cards.append(card)
                    if card.get('kind') == 'proposal_confirm':
                        proposals.append(card)

        payload = {
            'ok': error_ev is None,
            'mode': done_ev.get('mode', 'local_rule'),
            'context_key': ctx.context_key,
            'final_text': final_text,
            'cards': cards,
            'actions': actions,
            'proposals': proposals,
            'events': events,
        }
        if error_ev is not None:
            payload['code'] = error_ev.get('code', 'ERROR')
            payload['error'] = error_ev.get('message', '處理請求時發生錯誤')
        resp = JsonResponse(payload)
        resp['Cache-Control'] = 'no-store'
        return resp

    def event_stream():
        # Release auth DB connection before waiting on external LLM I/O
        connections.close_all()
        try:
            yield ': init\n\n'
            with contextlib.closing(
                run_agent_chat_stream(ctx, message, history, api_key=api_key, force_local=force_local)
            ) as stream:
                for ev in stream:
                    yield ev.to_sse()
        except Exception:
            yield AgentEvent('error', {
                'code': 'STREAM_ERROR',
                'message': '串流處理過程中發生非預期錯誤，請稍後再試或改用離線規則模式。',
                'can_fallback_local': True,
            }).to_sse()
        finally:
            connections.close_all()

    resp = StreamingHttpResponse(event_stream(), content_type='text/event-stream; charset=utf-8')
    resp['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    resp['X-Accel-Buffering'] = 'no'
    return resp


@require_POST
@staff_api_required
def agent_proposal_commit_api(request, proposal_id: int):
    """Human-only confirmation endpoint to commit a validated Game update proposal."""
    if is_rate_limited(f'rl:prop:u:{request.user.pk}', limit=30, window_sec=60):
        return JsonResponse({'ok': False, 'error': '提案操作過於頻繁，請稍候再試'}, status=429)
    pid, err_kind = parse_bounded_int(proposal_id)
    if err_kind or pid is None:
        return JsonResponse({'ok': False, 'error': '找不到該變更提案'}, status=404)
    status_code, payload = commit_game_proposal(request.user, pid)
    resp = JsonResponse(payload, status=status_code)
    resp['Cache-Control'] = 'no-store'
    return resp


@require_POST
@staff_api_required
def agent_proposal_reject_api(request, proposal_id: int):
    """Human-only endpoint to cancel a pending Game update proposal."""
    if is_rate_limited(f'rl:prop:u:{request.user.pk}', limit=30, window_sec=60):
        return JsonResponse({'ok': False, 'error': '提案操作過於頻繁，請稍候再試'}, status=429)
    pid, err_kind = parse_bounded_int(proposal_id)
    if err_kind or pid is None:
        return JsonResponse({'ok': False, 'error': '找不到該變更提案'}, status=404)
    status_code, payload = reject_game_proposal(request.user, pid)
    resp = JsonResponse(payload, status=status_code)
    resp['Cache-Control'] = 'no-store'
    return resp
