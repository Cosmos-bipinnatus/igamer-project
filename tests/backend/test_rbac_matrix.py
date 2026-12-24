from datetime import date

from django.contrib.auth.models import Permission, User
import pytest

from games.agent_policy import (
    AgentContext,
    ScopePolicy,
    assign_role_permissions,
    can_access_analytics,
    can_view_event_analytics,
    is_safe_internal_url,
    parse_bounded_int,
    resolve_staff_landing_url,
)
from games.agent_tools import get_allowed_nav_routes, get_tools_for_context
from games.game_proposals import create_game_update_proposal
from games.models import Profile
from tests.factories import make_event, make_feedback, make_game


def _make_staff_with_perms(username, *codenames):
    user = User.objects.create_user(username, f'{username}@example.com', 'StaffPass!!123', is_staff=True)
    perms = [Permission.objects.get(codename=code) for code in codenames]
    user.user_permissions.set(perms)
    return user


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize(
    ('role_fixture', 'url', 'expected_status'),
    [
        ('guest', '/admin/', 302),
        ('adult_member', '/admin/', 302),
        ('superuser', '/admin/', 302),
        ('superuser', '/admin/dashboard/', 200),
        ('superuser', '/admin/overview/', 404),
        ('superuser', '/admin/games/game/', 200),
        ('superuser', '/admin/games/profile/', 200),
        ('superuser', '/admin/auth/user/', 200),
        ('superuser', '/admin/games/uievent/', 200),
        ('superuser', '/admin/games/uievent/add/', 403),
        ('superuser', '/admin/games/feedback/', 200),
        ('superuser', '/admin/games/feedback/add/', 403),
        ('superuser', '/admin/games/adminactionproposal/', 200),
        ('superuser', '/admin/games/adminactionproposal/add/', 403),
        ('game_manager', '/admin/dashboard/', 403),
        ('game_manager', '/admin/games/game/', 200),
        ('ux_analyst', '/admin/dashboard/', 200),
        ('ux_analyst', '/admin/games/game/', 200),
        ('junior_analyst', '/admin/dashboard/', 200),
        ('junior_analyst', '/admin/dashboard/export/feedback/', 403),
    ],
)
def test_rbac_url_access_matrix(request, guest_client, role_fixture, url, expected_status):
    if role_fixture != 'guest':
        user = request.getfixturevalue(role_fixture)
        guest_client.force_login(user)
    resp = guest_client.get(url)
    assert resp.status_code == expected_status


@pytest.mark.django_db
@pytest.mark.security
def test_admin_root_redirect_destinations_by_role(guest_client, superuser, game_manager, adult_member):
    # Anonymous & non-staff -> /admin/login/
    assert '/admin/login/' in guest_client.get('/admin/')['Location']
    guest_client.force_login(adult_member)
    assert '/admin/login/' in guest_client.get('/admin/')['Location']

    # Superuser -> /admin/dashboard/
    guest_client.force_login(superuser)
    assert guest_client.get('/admin/')['Location'] == '/admin/dashboard/'

    # Game manager -> /admin/games/game/
    guest_client.force_login(game_manager)
    assert guest_client.get('/admin/')['Location'] == '/admin/games/game/'


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize(
    ('perms', 'expected_location'),
    [
        (('view_feedback',), '/admin/dashboard/'),
        (('view_game',), '/admin/games/game/'),
        (('view_adminactionproposal',), '/admin/games/adminactionproposal/'),
        (('add_game',), '/admin/games/game/add/'),
        (('view_profile',), '/admin/games/profile/'),
        (('add_profile',), '/admin/games/profile/add/'),
        (('view_user',), '/admin/auth/user/'),
        (('add_user',), '/admin/auth/user/add/'),
        ((), None),
    ],
)
def test_resolve_staff_landing_url_single_permission_matrix(guest_client, perms, expected_location):
    staff = _make_staff_with_perms(f'landing_{"_".join(perms) or "zero"}', *perms)
    assert resolve_staff_landing_url(staff) == expected_location
    guest_client.force_login(staff)
    resp = guest_client.get('/admin/')
    if expected_location is None:
        assert resp.status_code == 403
    else:
        assert resp.status_code == 302
        assert resp['Location'] == expected_location


@pytest.mark.django_db
@pytest.mark.security
def test_zero_perm_staff_blocked_from_admin_and_agent_chat(guest_client):
    zero_staff = _make_staff_with_perms('zero_staff_rbac')
    assert can_view_event_analytics(None) is False
    assert can_access_analytics(None) is False
    assert resolve_staff_landing_url(None) is None

    guest_client.force_login(zero_staff)
    assert guest_client.get('/admin/').status_code == 403
    r_chat = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': '/go 遊戲管理', 'stream': False, 'force_local': True, 'context_key': 'other_admin', 'page_context': {'page_scope': 'other_admin'}},
        content_type='application/json',
    )
    assert r_chat.status_code == 403


@pytest.mark.django_db
@pytest.mark.security
def test_ux_analyst_can_open_game_changeform_and_never_gets_propose_tool(guest_client, ux_analyst):
    game = make_game()
    guest_client.force_login(ux_analyst)
    assert guest_client.get(f'/admin/games/game/{game.pk}/change/').status_code == 200

    ctx = AgentContext(user=ux_analyst, page_scope='game_changelist')
    tools = get_tools_for_context(ctx)
    assert 'inspect_game_health' in tools
    assert 'propose_game_update' not in tools
    health = tools['inspect_game_health'].handler(ctx, {})
    assert health.data['scope']['analytics_included'] is True
    assert 'interaction_metrics' in health.data['rows'][0]


@pytest.mark.django_db
@pytest.mark.security
def test_game_manager_health_tool_isolates_events_and_feedback(guest_client, game_manager):
    game = make_game()
    make_event(page_id='play', test_phase='peer_test', data={'game_id': game.pk})
    make_feedback(page_id='play', rating='dislike', test_phase='peer_test', comment='倒讚內容')

    guest_client.force_login(game_manager)
    r = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': '檢查所有遊戲沙盒健康度', 'stream': False, 'force_local': True, 'context_key': 'game_changelist', 'page_context': {'page_scope': 'game_changelist'}},
        content_type='application/json',
    )
    assert r.status_code == 200
    assert r.json()['ok'] is True
    assert '不含玩家行為事件統計' in r.json()['final_text']

    ctx = AgentContext(user=game_manager, page_scope='game_changelist')
    tools = get_tools_for_context(ctx)
    assert 'inspect_game_health' in tools
    assert 'propose_game_update' in tools
    health = tools['inspect_game_health'].handler(ctx, {})
    assert health.data['scope']['analytics_included'] is False
    for row in health.data['rows']:
        assert 'interaction_metrics' not in row


@pytest.mark.django_db
@pytest.mark.security
def test_feedback_plus_game_staff_omits_interaction_metrics_in_game_health():
    make_game()
    staff = _make_staff_with_perms('fb_game_staff', 'view_feedback', 'view_game')
    ctx = AgentContext(user=staff, page_scope='game_changelist')
    health = get_tools_for_context(ctx)['inspect_game_health'].handler(ctx, {})
    assert health.data['scope']['analytics_included'] is False
    for row in health.data['rows']:
        assert 'interaction_metrics' not in row


@pytest.mark.django_db
@pytest.mark.security
def test_junior_analyst_tools_and_views_exclude_unauthorized_feedback_and_events(guest_client, junior_analyst):
    ctx = AgentContext(user=junior_analyst, page_scope='dashboard', view_type='chart', view_id='daily')
    tools = get_tools_for_context(ctx)
    switch_enum = tools['propose_view_switch'].parameters_schema['properties']['target_view_id']['enum']
    for denied in ('feedback', 'snap_feedback', 'snap_events'):
        assert denied not in switch_enum
    assert 'find_game_shortcuts' not in tools
    assert 'propose_game_update' not in tools

    guest_client.force_login(junior_analyst)
    for denied_vid, denied_vtype in (('snap_events', 'snapshot'), ('snap_feedback', 'snapshot'), ('feedback', 'chart')):
        r = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '查詢',
                'stream': False,
                'page_context': {'page_scope': 'dashboard', 'view_type': denied_vtype, 'view_id': denied_vid, 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
        )
        assert r.status_code == 403

    r_cross = guest_client.post(
        '/admin/api/agent/chat/',
        {
            'message': '為什麼會有倒讚？',
            'stream': False,
            'force_local': True,
            'context_key': 'dashboard:daily:all:all',
            'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
        },
        content_type='application/json',
    )
    assert r_cross.status_code == 200
    assert r_cross.json()['actions'] == []
    assert '無' in r_cross.json()['final_text']


@pytest.mark.django_db
@pytest.mark.security
def test_feedback_only_staff_chat_blocks_daily_and_allows_feedback(guest_client):
    fb_only = _make_staff_with_perms('fb_only_chat', 'view_feedback')
    guest_client.force_login(fb_only)
    r_daily = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': '分析每日趨勢', 'stream': False, 'force_local': True, 'context_key': 'dashboard:daily:all:all', 'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'}},
        content_type='application/json',
    )
    assert r_daily.status_code == 403

    r_fb = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': '整理回饋統計', 'stream': False, 'force_local': True, 'context_key': 'dashboard:feedback:all:all', 'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'feedback', 'phase': 'all', 'time_range': 'all'}},
        content_type='application/json',
    )
    assert r_fb.status_code == 200


@pytest.mark.django_db
@pytest.mark.security
def test_limited_staff_nav_routes_and_audit_subtab_hiding(guest_client):
    view_only = _make_staff_with_perms('view_game_only', 'view_game')
    urls = [r['url'] for r in get_allowed_nav_routes(view_only)]
    assert '/admin/games/game/' in urls
    for hidden in ('/admin/dashboard/', '/admin/auth/user/', '/admin/games/profile/', '/admin/games/game/add/'):
        assert hidden not in urls

    gm_no_audit = _make_staff_with_perms('gm_no_audit_staff', 'view_game', 'change_game')
    guest_client.force_login(gm_no_audit)
    html = guest_client.get('/admin/games/game/').content.decode('utf-8')
    assert '/admin/games/adminactionproposal/' not in html

    r_nav = guest_client.post(
        '/admin/api/agent/chat/',
        {'message': '/go AI 變更稽核紀錄', 'stream': False, 'force_local': True, 'context_key': 'game_changelist', 'page_context': {'page_scope': 'game_changelist'}},
        content_type='application/json',
    )
    assert r_nav.status_code == 200
    for act in r_nav.json().get('actions', []):
        assert 'adminactionproposal' not in act.get('url', '')


@pytest.mark.django_db
@pytest.mark.security
def test_proposal_and_profile_admin_render_zero_dead_user_fk_links(guest_client, game_manager):
    game = make_game()
    prop, _ = create_game_update_proposal(game_manager, game.pk, {'tags': '測試'})
    audit_only = _make_staff_with_perms('audit_only_fk', 'view_adminactionproposal')
    guest_client.force_login(audit_only)
    for url in ('/admin/games/adminactionproposal/', f'/admin/games/adminactionproposal/{prop.pk}/change/'):
        resp = guest_client.get(url)
        assert resp.status_code == 200
        assert '/admin/auth/user/' not in resp.content.decode('utf-8')

    member = User.objects.create_user('fk_plain_member', 'm@example.com', 'MemPass!!123')
    profile = Profile.objects.create(user=member, birthdate=date(2000, 1, 1))
    prof_only = _make_staff_with_perms('prof_only_fk', 'view_profile')
    guest_client.force_login(prof_only)
    for url in ('/admin/games/profile/', f'/admin/games/profile/{profile.pk}/change/'):
        resp = guest_client.get(url)
        assert resp.status_code == 200
        assert '/admin/auth/user/' not in resp.content.decode('utf-8')


@pytest.mark.django_db
@pytest.mark.security
def test_scope_policy_validation_errors_and_role_assignment_error(superuser, junior_analyst):
    with pytest.raises(ValueError):
        assign_role_permissions(superuser, 'unknown_role')

    # Invalid page_scope -> 400
    _, code, _ = ScopePolicy.build_and_authorize_context(superuser, {'page_scope': 'hacked'})
    assert code == 400

    # Mismatched view_type -> 400
    _, code, _ = ScopePolicy.build_and_authorize_context(
        superuser, {'page_scope': 'dashboard', 'view_id': 'daily', 'view_type': 'snapshot'}
    )
    assert code == 400

    # game_changelist / game_changeform without game perms -> 403
    _, code, _ = ScopePolicy.build_and_authorize_context(junior_analyst, {'page_scope': 'game_changelist'})
    assert code == 403
    _, code, _ = ScopePolicy.build_and_authorize_context(junior_analyst, {'page_scope': 'game_changeform', 'game_id': 1})
    assert code == 403

    # game_changeform invalid game_id type -> 400; missing game -> 404
    _, code, _ = ScopePolicy.build_and_authorize_context(superuser, {'page_scope': 'game_changeform', 'game_id': 'abc'})
    assert code == 400
    _, code, _ = ScopePolicy.build_and_authorize_context(superuser, {'page_scope': 'game_changeform', 'game_id': 99999})
    assert code == 404

    # allowed_switch_targets outside dashboard is empty
    assert ScopePolicy.allowed_switch_targets(AgentContext(user=superuser, page_scope='other_admin')) == []
    assert ScopePolicy.allowed_dashboard_views(None) == []


@pytest.mark.security
@pytest.mark.parametrize(
    ('url', 'expected'),
    [
        ('/admin/dashboard/?view=funnel', True),
        ('/admin/games/uievent/', True),
        ('/admin/games/uievent/12/', True),
        ('/admin/games/adminactionproposal/', True),
        ('/', True),
        ('//evil.com/admin/', False),
        ('javascript:alert(1)', False),
        ('/admin/games/uievent/%61dd/', False),
        ('/admin/games/game/../../games/uievent/add/', False),
        ('/admin/games/uievent/1/delete/', False),
        ('/admin/games/uievent/unknown_action/', False),
        ('/admin//games/uievent/add/', False),
        ('/admin/games/adminactionproposal/add/', False),
        ('/admin/games/adminactionproposal/1/delete/', False),
        ('/admin/evil\x00path', False),
        (123, False),
    ],
)
def test_is_safe_internal_url_allowlist_and_traversal_blocking(url, expected):
    assert is_safe_internal_url(url) is expected


@pytest.mark.security
@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        (42, (42, '')),
        ('42', (42, '')),
        ('9' * 5000, (None, 'range')),
        ('１２', (None, 'type')),
        (True, (None, 'type')),
        (1.9, (None, 'type')),
        ('', (None, 'type')),
        (None, (None, 'type')),
        (-5, (None, 'range')),
    ],
)
def test_parse_bounded_int_strict_validation(raw, expected):
    assert parse_bounded_int(raw) == expected
