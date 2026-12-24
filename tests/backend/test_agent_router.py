import json
from unittest.mock import patch

from django.test import Client
import pytest

from games.agent_policy import AgentContext
from games.agent_tools import _detect_filters_from_query, get_tools_for_context, score_navigation_matches
from games.ai_gateway import _build_system_instruction, _parse_offline_proposal_command
from tests.backend.fakes import FakeSSEResponse
from tests.factories import make_event, make_feedback, make_game


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize('url', ['/admin/api/agent/chat/', '/admin/api/agent/proposals/1/commit/'])
def test_agent_endpoints_return_401_for_anonymous_and_403_for_member(guest_client, adult_member, url):
    assert guest_client.post(url, {'message': '漏斗'}, content_type='application/json').status_code == 401
    guest_client.force_login(adult_member)
    assert guest_client.post(url, {'message': '漏斗'}, content_type='application/json').status_code == 403


@pytest.mark.django_db
@pytest.mark.security
def test_agent_chat_enforces_post_method_and_csrf(superuser):
    c = Client(enforce_csrf_checks=True)
    c.force_login(superuser)
    assert c.get('/admin/api/agent/chat/').status_code == 405
    assert c.post('/admin/api/agent/chat/', {'message': '遊戲'}, content_type='application/json').status_code == 403
    c.get('/admin/')
    token = c.cookies['csrftoken'].value
    ok = c.post(
        '/admin/api/agent/chat/',
        {'message': '/go 新增遊戲', 'stream': False},
        content_type='application/json',
        HTTP_X_CSRFTOKEN=token,
    )
    assert ok.status_code == 200
    assert ok.json()['ok'] is True
    assert ok.json()['mode'] == 'fast_nav'


@pytest.mark.django_db
@pytest.mark.security
def test_agent_fast_nav_routes_allowlisted_without_forbidden_admin_actions(guest_client, superuser):
    guest_client.force_login(superuser)
    r = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': '/go 行為事件 原始紀錄', 'stream': False},
        content_type='application/json',
    )
    assert r.status_code == 200
    assert r.json()['mode'] == 'fast_nav'
    urls = [a['url'] for a in r.json()['actions']]
    assert any('/admin/games/uievent/' in u for u in urls)
    assert not any('/uievent/add' in u or '/feedback/add' in u or '/adminactionproposal/add' in u for u in urls)


@pytest.mark.django_db
def test_agent_cross_view_proposes_switch_and_rejects_invalid_view_id(guest_client, superuser):
    make_feedback(page_id='home', rating='dislike', comment='測試倒讚')
    guest_client.force_login(superuser)

    r = guest_client.post(
        '/admin/api/agent/chat/',
        {
            'message': '為什麼會有倒讚？',
            'stream': False,
            'context_key': 'dashboard:daily:all:all',
            'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
        },
        content_type='application/json',
    )
    assert r.status_code == 200
    assert any(a.get('kind') == 'switch_view' for a in r.json()['actions'])

    bad = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': '看會員資料', 'stream': False, 'page_context': {'page_scope': 'dashboard', 'view_type': 'snapshot', 'view_id': 'auth_user'}},
        content_type='application/json',
    )
    assert bad.status_code == 400


@pytest.mark.django_db
def test_agent_snap_events_offline_prompt_does_not_misroute(guest_client, superuser):
    make_event(event_id='ev-invalid-1', event_type='form_invalid', page_id='home', target_id='auth_form', test_phase='self_test', data={'field': 'auth'})
    guest_client.force_login(superuser)
    r = guest_client.post(
        '/admin/api/agent/chat/',
        {
            'message': '有沒有表單驗證失敗樣本？',
            'stream': False,
            'context_key': 'dashboard:snap_events:all:all',
            'page_context': {'page_scope': 'dashboard', 'view_type': 'snapshot', 'view_id': 'snap_events', 'phase': 'all', 'time_range': 'all'},
        },
        content_type='application/json',
    )
    assert r.status_code == 200
    assert r.json()['actions'] == []
    assert '去識別化操作樣本' in r.json()['final_text']


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize('bad_key', ['bad', '   ', 'AIzaSyFakeKey\r\nEvil: 1'])
def test_agent_chat_rejects_invalid_gemini_key_header_with_400(guest_client, superuser, bad_key):
    guest_client.force_login(superuser)
    r = guest_client.post(
        '/admin/api/agent/chat/',
        {
            'message': '查詢漏斗',
            'stream': False,
            'context_key': 'dashboard:funnel:all:all',
            'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'funnel', 'phase': 'all', 'time_range': 'all'},
        },
        content_type='application/json',
        HTTP_X_GEMINI_API_KEY=bad_key,
    )
    assert r.status_code == 400


@pytest.mark.django_db
@pytest.mark.security
def test_agent_chat_rejects_nul_byte_in_message(guest_client, superuser):
    guest_client.force_login(superuser)
    r = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': 'hello\x00world', 'stream': False, 'force_local': True, 'context_key': 'other_admin', 'page_context': {'page_scope': 'other_admin'}},
        content_type='application/json',
    )
    assert r.status_code == 400


@pytest.mark.django_db
@pytest.mark.security
def test_agent_chat_omitted_context_key_clears_history_fail_closed(guest_client, superuser):
    guest_client.force_login(superuser)
    captured = []

    def fake_open(req, timeout=10.0):
        captured.append(req)
        return FakeSSEResponse(['data: ' + json.dumps({'candidates': [{'content': {'parts': [{'text': 'ok'}]}}]}) + '\n\n'])

    with patch('games.ai_gateway._urlopen_gemini', side_effect=fake_open):
        ok = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '新問題',
                'stream': False,
                'history': [{'role': 'user', 'text': 'PREV_VIEW_SECRET'}],
                'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
        )
    assert ok.status_code == 200
    sent_body = json.loads(captured[0].data.decode('utf-8'))
    assert 'PREV_VIEW_SECRET' not in json.dumps(sent_body['contents'])


@pytest.mark.django_db
@pytest.mark.security
def test_taint_isolation_hides_propose_game_update_even_for_superuser(superuser):
    fb_ctx = AgentContext(
        user=superuser,
        page_scope='dashboard',
        view_type='snapshot',
        view_id='snap_feedback',
        is_tainted=True,
    )
    assert 'propose_game_update' not in get_tools_for_context(fb_ctx)


@pytest.mark.django_db
def test_system_instructions_prohibit_latex_across_all_scopes(superuser):
    game = make_game()
    for ctx in (
        AgentContext(user=superuser, page_scope='other_admin'),
        AgentContext(user=superuser, page_scope='dashboard', view_type='chart', view_id='daily'),
        AgentContext(user=superuser, page_scope='game_changeform', game_id=game.pk),
    ):
        assert 'LaTeX' in _build_system_instruction(ctx)


@pytest.mark.django_db
def test_detect_filters_and_navigation_scoring_for_live_phase(superuser):
    assert _detect_filters_from_query('查看一般使用回饋')[0] == 'live'
    assert _detect_filters_from_query('show live feedback')[0] == 'live'
    assert _detect_filters_from_query('deliver feedback myself')[0] == 'all'

    _, routes, detected_phase, _ = score_navigation_matches(superuser, '查看一般使用回饋')
    assert detected_phase == 'live'
    assert any('phase=live' in r['url'] for r in routes)


@pytest.mark.django_db
def test_offline_proposal_parser_precision(game_manager):
    game = make_game()
    ctx = AgentContext(user=game_manager, page_scope='game_changeform', game_id=game.pk)
    parsed = _parse_offline_proposal_command(ctx, '標籤改為 60秒挑戰')
    assert parsed is not None
    assert parsed['changes'] == {'tags': '60秒挑戰'}
    assert _parse_offline_proposal_command(ctx, '這款遊戲分級 12+ 合理嗎？') is None
