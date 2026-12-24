import io
import json
import time
from unittest.mock import patch
import urllib.error

import pytest

from games.ai_gateway import _STREAM_LIMITER, _stream_gemini_round
from tests.backend.fakes import ChunkSSEResponse, FakeSSEResponse
from tests.factories import make_event


@pytest.mark.django_db
def test_gemini_pure_aggregate_chart_uses_single_round_context_prefetch(guest_client, superuser):
    make_event(event_id='ev-g1', test_phase='peer_test')
    guest_client.force_login(superuser)

    single_sse = [
        'data: ' + json.dumps({'candidates': [{'content': {'parts': [{'text': '首頁目前共有 1 筆事件（單輪預載完成）。'}]}}]}) + '\n\n'
    ]
    captured = []

    def fake_open(req, timeout=10.0):
        captured.append(req)
        return FakeSSEResponse(single_sse)

    with patch('games.ai_gateway._urlopen_gemini', side_effect=fake_open):
        resp = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '摘要目前趨勢圖',
                'stream': False,
                'context_key': 'dashboard:daily:all:all',
                'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='AIzaTestKeyForUnitTest12345',
        )
    assert resp.status_code == 200
    assert len(captured) == 1
    body = json.loads(captured[0].data.decode('utf-8'))
    assert '<locked_view_fact>' in body['contents'][-1]['parts'][0]['text']
    assert '單輪預載完成' in resp.json()['final_text']


@pytest.mark.django_db
@pytest.mark.security
def test_gemini_multi_round_fc_preserves_thought_signature_headers_and_model_lock(guest_client, superuser):
    guest_client.force_login(superuser)
    round1_sse = [
        'data: '
        + json.dumps({
            'candidates': [{
                'content': {
                    'parts': [{
                        'functionCall': {'name': 'inspect_current_snapshot', 'args': {'rating_filter': 'all'}},
                        'thoughtSignature': 'sig_opaque_123',
                    }]
                }
            }]
        })
        + '\n\n'
    ]
    round2_sse = [
        'data: ' + json.dumps({'candidates': [{'content': {'parts': [{'text': '目前回饋檢視完成。'}]}}]}) + '\n\n'
    ]
    reqs = []

    def fake_open(req, timeout=10.0):
        reqs.append(req)
        return FakeSSEResponse(round1_sse if len(reqs) == 1 else round2_sse)

    with patch('games.ai_gateway._urlopen_gemini', side_effect=fake_open):
        resp = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '整理目前文字回饋重點',
                'stream': False,
                'context_key': 'dashboard:snap_feedback:all:all',
                'page_context': {'page_scope': 'dashboard', 'view_type': 'snapshot', 'view_id': 'snap_feedback', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='AIzaTestKeyForUnitTest12345',
        )

    assert resp.status_code == 200
    assert '目前回饋檢視完成' in resp.json()['final_text']
    assert len(reqs) == 2

    req1 = reqs[0]
    assert 'gemini-3.5-flash-lite' in req1.full_url
    assert 'gemini-3.8-flash' not in req1.full_url
    assert 'AIzaTestKeyForUnitTest12345' not in req1.full_url
    assert req1.get_header('X-goog-api-key') == 'AIzaTestKeyForUnitTest12345'
    body1 = json.loads(req1.data.decode('utf-8'))
    assert body1['generationConfig']['thinkingConfig']['thinkingLevel'] == 'LOW'
    assert 'thinkingBudget' not in body1['generationConfig']['thinkingConfig']

    body2 = json.loads(reqs[1].data.decode('utf-8'))
    assert body2['contents'][-2]['parts'][0]['thoughtSignature'] == 'sig_opaque_123'


@pytest.mark.django_db
def test_gemini_parallel_tools_padded_1_to_1_and_text_thought_sig_preserved(guest_client, superuser):
    guest_client.force_login(superuser)
    round1 = [
        'data: '
        + json.dumps({
            'candidates': [{
                'content': {
                    'parts': [
                        {'text': '規劃中', 'thoughtSignature': 'sig_text_1'},
                        {'functionCall': {'id': 'c1', 'name': 'inspect_current_chart', 'args': {}}},
                        {'functionCall': {'id': 'c2', 'name': 'unknown_tool_a', 'args': {}}},
                        {'functionCall': {'id': 'c3', 'name': 'unknown_tool_b', 'args': {}}},
                        {'functionCall': {'id': 'c4', 'name': 'unknown_tool_c', 'args': {}}},
                    ]
                }
            }]
        })
        + '\n\n'
    ]
    round2 = ['data: ' + json.dumps({'candidates': [{'content': {'parts': [{'text': '完成分析。'}]}}]}) + '\n\n']
    reqs = []

    def fake_open(req, timeout=10.0):
        reqs.append(req)
        return FakeSSEResponse(round1 if len(reqs) == 1 else round2)

    with patch('games.ai_gateway._urlopen_gemini', side_effect=fake_open):
        r = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '測試平行工具',
                'stream': False,
                'context_key': 'dashboard:daily:all:all',
                'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
        )
    assert r.status_code == 200
    assert r.json()['ok'] is True
    b2 = json.loads(reqs[1].data.decode('utf-8'))
    assert b2['contents'][-2]['parts'][0] == {'text': '規劃中', 'thoughtSignature': 'sig_text_1'}
    user_parts = b2['contents'][-1]['parts']
    assert len(user_parts) == 4
    assert user_parts[0]['functionResponse']['id'] == 'c1'
    assert user_parts[3]['functionResponse']['id'] == 'c4'


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('status_code', 'reason', 'expected_code'),
    [
        (429, 'Too Many Requests', 'RATE_LIMIT'),
        (503, 'Service Unavailable', 'SERVICE_UNAVAILABLE'),
    ],
)
def test_gemini_http_errors_map_code_and_release_limiter(guest_client, superuser, status_code, reason, expected_code):
    guest_client.force_login(superuser)
    err = urllib.error.HTTPError(
        'https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent?alt=sse',
        status_code,
        reason,
        hdrs=None,
        fp=io.BytesIO(b'{"error":{"message":"err"}}'),
    )
    with patch('games.ai_gateway._urlopen_gemini', side_effect=err):
        r = guest_client.post(
            '/admin/api/agent/chat/',
            {
                'message': '分析目前圖表',
                'stream': False,
                'context_key': 'dashboard:daily:all:all',
                'page_context': {'page_scope': 'dashboard', 'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='AIzaTestKeyForUnitTest12345',
        )
    assert r.status_code == 200
    body = r.json()
    assert body['ok'] is False
    assert body['code'] == expected_code
    assert body['events'][-1]['data']['code'] == expected_code
    active_total, by_user = _STREAM_LIMITER.snapshot()
    assert active_total == 0
    assert by_user == {}


def test_stream_gemini_round_reassembles_crlf_split_across_read1_chunks():
    p1 = 'data: {"candidates":[{"content":{"parts":\r'
    p2 = '\ndata: [{"text":"跨包成功"}]}}]}\r\n\r\n'
    with patch('games.ai_gateway._urlopen_gemini', return_value=ChunkSSEResponse([p1.encode('utf-8'), p2.encode('utf-8')])):
        out = list(
            _stream_gemini_round(
                'AIzaValidKeyForTesting123456',
                'gemini-3.5-flash-lite',
                'low',
                'sys',
                [{'role': 'user', 'parts': [{'text': 'hi'}]}],
                [],
                'AUTO',
                time.monotonic() + 10,
            )
        )
    deltas = [val for kind, val in out if kind == 'delta']
    assert ''.join(deltas) == '跨包成功'
