import pytest

from games.models import Feedback
from tests.factories import make_feedback, make_game


@pytest.mark.django_db
def test_receive_feedback_stores_valid_submission(guest_client):
    resp = guest_client.post(
        '/api/feedback/',
        {'page_id': 'home', 'rating': 'like', 'comment': '方便使用', 'test_phase': 'live'},
        content_type='application/json',
    )
    assert resp.status_code == 200
    fb = Feedback.objects.get(pk=resp.json()['id'])
    assert fb.comment == '方便使用'
    assert fb.test_phase == 'live'


@pytest.mark.django_db
@pytest.mark.parametrize(
    'payload',
    [
        {'page_id': 'home', 'rating': 'like', 'comment': '   '},
        {'page_id': 'home', 'rating': 'like', 'comment': 'good\x00bad'},
    ],
)
def test_receive_feedback_rejects_blank_or_nul_comment(guest_client, payload):
    resp = guest_client.post('/api/feedback/', payload, content_type='application/json')
    assert resp.status_code == 400


@pytest.mark.django_db
@pytest.mark.security
def test_export_feedback_csv_untruncated_masked_and_formula_safe(guest_client, superuser):
    game = make_game()
    for i in range(25):
        make_feedback(
            page_id='home',
            rating='like' if i % 2 == 0 else 'dislike',
            test_phase='peer_test' if i < 22 else 'self_test',
            game_id=game.id,
            comment=f'=CMD 測試意見 {i} 身分證A123456789 電話02-2345-6789',
        )
    guest_client.force_login(superuser)
    resp = guest_client.get('/admin/dashboard/export/feedback/?phase=peer_test&range=all')
    assert resp.status_code == 200
    body = resp.content.decode('utf-8-sig')
    lines = [ln for ln in body.strip().splitlines() if ln]
    assert len(lines) == 23  # 1 header + 22 peer_test rows
    assert '[ID]' in body
    assert '[PHONE]' in body
    assert 'A123456789' not in body
    assert "'=CMD" in body


@pytest.mark.django_db
def test_export_feedback_csv_filters_live_phase_with_chinese_label(guest_client, superuser):
    make_feedback(page_id='home', rating='like', test_phase='live', comment='新版很順暢')
    make_feedback(page_id='home', rating='dislike', test_phase='peer_test', comment='舊版測試')
    guest_client.force_login(superuser)
    resp = guest_client.get('/admin/dashboard/export/feedback/?phase=live&range=all')
    assert resp.status_code == 200
    text = resp.content.decode('utf-8-sig')
    assert '一般使用' in text
    assert '新版很順暢' in text
    assert '舊版測試' not in text


@pytest.mark.django_db
@pytest.mark.security
def test_export_feedback_csv_denies_staff_without_view_feedback(guest_client, game_manager):
    guest_client.force_login(game_manager)
    assert guest_client.get('/admin/dashboard/export/feedback/').status_code == 403
