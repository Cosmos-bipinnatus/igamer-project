import pytest

from games.ai_gateway import _STREAM_LIMITER


@pytest.mark.django_db
def test_agent_chat_real_sse_stream_headers_and_framing(guest_client, superuser):
    guest_client.force_login(superuser)
    resp = guest_client.post(
        '/admin/api/agent/chat/',
        {
            'message': '哪一天最多？',
            'force_local': True,
            'context_key': 'dashboard:daily:all:all',
            'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
        },
        content_type='application/json',
        HTTP_ACCEPT='text/event-stream',
    )
    assert resp.status_code == 200
    assert 'text/event-stream' in resp['Content-Type']
    assert resp['X-Accel-Buffering'] == 'no'
    chunks = b''.join(resp.streaming_content).decode('utf-8')
    assert ': init' in chunks
    assert 'event: done' in chunks


@pytest.mark.django_db
def test_stream_limiter_per_user_contention_falls_back_to_local_rule(guest_client, superuser):
    guest_client.force_login(superuser)
    acquired, _ = _STREAM_LIMITER.try_acquire(superuser.pk)
    assert acquired is True
    try:
        r_busy = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '分析',
                'stream': False,
                'context_key': 'dashboard:daily:all:all',
                'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
        )
        assert r_busy.status_code == 200
        assert r_busy.json()['ok'] is True
        assert r_busy.json()['mode'] == 'local_rule'
    finally:
        _STREAM_LIMITER.release(superuser.pk)


@pytest.mark.django_db
def test_stream_limiter_global_contention_falls_back_to_local_rule(guest_client, superuser):
    guest_client.force_login(superuser)
    dummy_keys = ['u1', 'u2', 'u3', 'u4']
    for dk in dummy_keys:
        assert _STREAM_LIMITER.try_acquire(dk)[0] is True
    try:
        r_glob = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '分析',
                'stream': False,
                'context_key': 'dashboard:daily:all:all',
                'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
        )
        assert r_glob.status_code == 200
        assert r_glob.json()['mode'] == 'local_rule'
    finally:
        for dk in dummy_keys:
            _STREAM_LIMITER.release(dk)
