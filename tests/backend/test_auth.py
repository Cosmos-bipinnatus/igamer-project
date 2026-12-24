import json

from django.test import RequestFactory
import pytest

from games.views import get_client_ip, parse_json_or_error


@pytest.mark.django_db
def test_register_valid_member_succeeds_and_logs_in(guest_client):
    resp = guest_client.post(
        '/api/auth/register/',
        data=json.dumps({
            'username': 'fresh_user',
            'email': 'fresh@example.com',
            'password': 'S3curePass!!',
            'birthdate': '2000-01-01',
        }),
        content_type='application/json',
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body['user']['username'] == 'fresh_user'
    assert body['user']['is_staff'] is False


@pytest.mark.django_db
@pytest.mark.parametrize(
    'payload',
    [
        {'username': None, 'email': 'a@b.com', 'password': 'StrongPassword!9', 'birthdate': '2000-01-01'},
        {'username': 'u_empty', 'email': '', 'password': 'StrongPassword!9', 'birthdate': '2000-01-01'},
        {'username': 'a' * 151, 'email': 'a@b.com', 'password': 'StrongPassword!9', 'birthdate': '2000-01-01'},
        {'username': 'u_longpw', 'email': 'a@b.com', 'password': 'P' * 129, 'birthdate': '2000-01-01'},
        {'username': 'bad user!', 'email': 'a@b.com', 'password': 'StrongPassword!9', 'birthdate': '2000-01-01'},
        {'username': 'u_bad_dob', 'email': 'a@example.com', 'password': 'StrongPassword!9', 'birthdate': '20000101'},
        {'username': 'u_future', 'email': 'a@example.com', 'password': 'StrongPassword!9', 'birthdate': '2099-01-01'},
        {'username': 'u_old', 'email': 'a@example.com', 'password': 'StrongPassword!9', 'birthdate': '1899-12-31'},
        {'username': 'u_feb30', 'email': 'a@example.com', 'password': 'StrongPassword!9', 'birthdate': '2000-02-30'},
        {'username': 'u_email', 'email': 'not-an-email', 'password': 'StrongPassword!9', 'birthdate': '2000-01-01'},
        {'username': 'u_weak', 'email': 'a@example.com', 'password': '123', 'birthdate': '2000-01-01'},
    ],
)
def test_register_invalid_payload_returns_400(guest_client, payload):
    resp = guest_client.post('/api/auth/register/', payload, content_type='application/json')
    assert resp.status_code == 400


@pytest.mark.django_db
def test_register_duplicate_username_returns_400(guest_client, adult_member):
    resp = guest_client.post(
        '/api/auth/register/',
        {
            'username': adult_member.username,
            'email': 'dup@example.com',
            'password': 'StrongPassword!9',
            'birthdate': '2000-01-01',
        },
        content_type='application/json',
    )
    assert resp.status_code == 400


@pytest.mark.django_db
def test_register_non_dict_json_returns_400(guest_client):
    resp = guest_client.post('/api/auth/register/', '["not-a-dict"]', content_type='application/json')
    assert resp.status_code == 400


@pytest.mark.django_db
@pytest.mark.security
def test_register_rate_limit_blocks_after_15_attempts(guest_client):
    for _ in range(15):
        r = guest_client.post('/api/auth/register/', {'username': ''}, content_type='application/json')
        assert r.status_code == 400
    blocked = guest_client.post('/api/auth/register/', {'username': ''}, content_type='application/json')
    assert blocked.status_code == 429


@pytest.mark.django_db
def test_login_valid_staff_returns_is_staff_true(guest_client, superuser):
    resp = guest_client.post(
        '/api/auth/login/',
        {'username': superuser.username, 'password': 'RootPass!!123'},
        content_type='application/json',
    )
    assert resp.status_code == 200
    assert resp.json()['user']['is_staff'] is True


@pytest.mark.django_db
def test_login_wrong_password_returns_400(guest_client, adult_member):
    resp = guest_client.post(
        '/api/auth/login/',
        {'username': adult_member.username, 'password': 'wrong'},
        content_type='application/json',
    )
    assert resp.status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize(
    'raw_body',
    [
        json.dumps({'username': {'a': 1}, 'password': 'x'}),
        json.dumps({'username': '', 'password': 'x'}),
        json.dumps(['list-not-dict']),
        '{invalid json',
    ],
)
def test_login_invalid_types_or_json_returns_400(guest_client, raw_body):
    resp = guest_client.post('/api/auth/login/', raw_body, content_type='application/json')
    assert resp.status_code == 400


@pytest.mark.django_db
@pytest.mark.security
def test_login_oversized_body_returns_413(guest_client):
    big = json.dumps({'username': 'x', 'password': 'y' * 5000})
    resp = guest_client.post('/api/auth/login/', big, content_type='application/json')
    assert resp.status_code == 413


@pytest.mark.django_db
@pytest.mark.security
def test_login_failure_rate_limit_blocks_on_11th_and_resets_on_success(guest_client, adult_member):
    for _ in range(10):
        r = guest_client.post(
            '/api/auth/login/',
            {'username': adult_member.username, 'password': 'wrong'},
            content_type='application/json',
        )
        assert r.status_code == 400
    blocked = guest_client.post(
        '/api/auth/login/',
        {'username': adult_member.username, 'password': 'wrong'},
        content_type='application/json',
    )
    assert blocked.status_code == 429


@pytest.mark.django_db
@pytest.mark.security
def test_login_valid_attempt_resets_failure_counter(guest_client, adult_member):
    for _ in range(5):
        guest_client.post(
            '/api/auth/login/',
            {'username': adult_member.username, 'password': 'wrong'},
            content_type='application/json',
        )
    ok = guest_client.post(
        '/api/auth/login/',
        {'username': adult_member.username, 'password': 'AdultPass!!123'},
        content_type='application/json',
    )
    assert ok.status_code == 200
    guest_client.post('/api/auth/logout/', {}, content_type='application/json')
    # Counter reset: another failure is still 400, not 429
    after = guest_client.post(
        '/api/auth/login/',
        {'username': adult_member.username, 'password': 'wrong'},
        content_type='application/json',
    )
    assert after.status_code == 400


@pytest.mark.django_db
def test_logout_clears_session(guest_client, adult_member):
    guest_client.force_login(adult_member)
    resp = guest_client.post('/api/auth/logout/', {}, content_type='application/json')
    assert resp.status_code == 200
    assert resp.json() == {'ok': True}


@pytest.mark.security
def test_get_client_ip_ignores_spoofed_xff_when_proxy_disabled(settings):
    rf = RequestFactory()
    req = rf.post('/api/auth/login/', HTTP_X_FORWARDED_FOR='1.2.3.4, 5.6.7.8', REMOTE_ADDR='127.0.0.1')
    settings.USE_PROXY_SSL = False
    assert get_client_ip(req) == '127.0.0.1'


@pytest.mark.security
def test_get_client_ip_uses_rightmost_xff_when_proxy_enabled(settings):
    rf = RequestFactory()
    req = rf.post('/api/auth/login/', HTTP_X_FORWARDED_FOR='1.2.3.4, 5.6.7.8', REMOTE_ADDR='127.0.0.1')
    settings.USE_PROXY_SSL = True
    assert get_client_ip(req) == '5.6.7.8'


@pytest.mark.security
def test_get_client_ip_handles_invalid_ip_gracefully(settings):
    rf = RequestFactory()
    req = rf.post('/api/auth/login/', HTTP_X_FORWARDED_FOR='not-an-ip', REMOTE_ADDR='bad-remote')
    settings.USE_PROXY_SSL = True
    assert get_client_ip(req) == 'unknown'


def test_parse_json_or_error_require_dict_rejects_list():
    rf = RequestFactory()
    req = rf.post('/api/test/', data='[1,2,3]', content_type='application/json')
    parsed, err = parse_json_or_error(req, require_dict=True)
    assert parsed is None
    assert err.status_code == 400
