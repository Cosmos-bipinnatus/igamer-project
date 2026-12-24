from datetime import timedelta

from django.test import Client
from django.utils import timezone
import pytest

from games.models import UIEvent


def _event_payload(**overrides):
    base = {
        'event_id': 'event-1',
        'session_id': 'session-1',
        'seq': 1,
        'event_type': 'page_view',
        'page_id': 'home',
        'occurred_at': timezone.now().isoformat(),
        'ui_version': 'v2',
        'test_phase': 'peer_test',
        'data': {},
    }
    base.update(overrides)
    return base


@pytest.mark.django_db
@pytest.mark.security
def test_receive_event_filters_allowlist_and_supports_idempotent_retry(guest_client):
    payload = _event_payload(data={'keyword_length': 4, 'password': 'must-not-store'})
    r1 = guest_client.post('/api/events/', payload, content_type='application/json')
    assert r1.status_code == 200

    r2 = guest_client.post('/api/events/', payload, content_type='application/json')
    assert r2.status_code == 200
    assert r2.json()['id'] == r1.json()['id']
    assert r2.json()['duplicate'] is True
    assert UIEvent.objects.count() == 1
    assert UIEvent.objects.get().data == {'keyword_length': 4}


@pytest.mark.django_db
@pytest.mark.security
def test_receive_event_same_id_different_payload_returns_409(guest_client):
    payload = _event_payload(data={'keyword_length': 4})
    assert guest_client.post('/api/events/', payload, content_type='application/json').status_code == 200
    conflict = guest_client.post('/api/events/', {**payload, 'seq': 2}, content_type='application/json')
    assert conflict.status_code == 409


@pytest.mark.django_db
@pytest.mark.parametrize(
    'payload_overrides',
    [
        {'__empty__': True},
        {'seq': True},
        {'occurred_at': '2026-01-01T00:00:00'},
        {'event_type': 'page_duration', 'data': {'visible_ms': -1}},
        {'event_type': 'page_duration', 'data': {'visible_ms': 99_999_999}},
        {'page_id': 'unknown'},
        {'test_phase': 'all'},
        {'test_phase': 'invalid_phase'},
        {'event_type': 'filter_change', 'data': {'category': '不存在的分類'}},
    ],
)
def test_receive_event_rejects_invalid_payloads_with_400(guest_client, payload_overrides):
    if payload_overrides.get('__empty__'):
        payload = {}
    else:
        payload = _event_payload(**payload_overrides)
    resp = guest_client.post('/api/events/', payload, content_type='application/json')
    assert resp.status_code == 400
    assert UIEvent.objects.count() == 0


@pytest.mark.django_db
def test_receive_event_rejects_future_timestamp_with_400(guest_client):
    future = (timezone.now() + timedelta(days=2)).isoformat()
    resp = guest_client.post('/api/events/', _event_payload(occurred_at=future), content_type='application/json')
    assert resp.status_code == 400
    assert UIEvent.objects.count() == 0


@pytest.mark.django_db
@pytest.mark.parametrize('phase', ['live', 'peer_test', 'self_test'])
def test_receive_event_accepts_valid_test_phases(guest_client, phase):
    resp = guest_client.post(
        '/api/events/',
        _event_payload(event_id=f'ev-{phase}', test_phase=phase),
        content_type='application/json',
    )
    assert resp.status_code == 200
    assert UIEvent.objects.get(event_id=f'ev-{phase}').test_phase == phase


@pytest.mark.django_db
@pytest.mark.security
def test_receive_event_enforces_csrf():
    c = Client(enforce_csrf_checks=True)
    assert c.post('/api/events/', _event_payload(), content_type='application/json').status_code == 403
    c.get('/')
    token = c.cookies['csrftoken'].value
    ok = c.post('/api/events/', _event_payload(), content_type='application/json', HTTP_X_CSRFTOKEN=token)
    assert ok.status_code == 200
