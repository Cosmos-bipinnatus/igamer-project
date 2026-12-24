from datetime import timedelta

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Permission
from django.test import Client
from django.utils import timezone
import pytest

from games.agent_policy import AgentContext
from games.agent_tools import get_tools_for_context
from games.game_proposals import (
    commit_game_proposal,
    create_game_update_proposal,
    reject_game_proposal,
)
from games.models import AdminActionProposal
from tests.factories import make_game


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize(
    'bad_changes',
    [
        {},
        {'score': '5.0'},
        {'rating_level': 12.9},
        {'rating_level': True},
        {'rating_level': 13},
        {'title': 123},
        {'title': ''},
        {'title': 'a' * 121},
        {'title': 'Line1\nLine2'},
        {'en_title': 'e' * 121},
        {'category': '不存在的分類'},
        {'players': ''},
        {'tags': 't' * 256},
        {'description': ''},
        {'description': 'ok\x00bad'},
        {'controls_type': 'UNKNOWN_CTRL'},
        {'cover_gradient': 'url(https://evil)'},
        {'rating_label': ''},
        {'rating_desc': 'd' * 1001},
        {'game_file': 'not_in_catalog.html'},
        {'rating_level': 12, 'rating_label': '0+ 普通級'},
    ],
)
def test_create_proposal_rejects_invalid_fields_and_values(game_manager, bad_changes):
    game = make_game(game_file='2048.html')
    with pytest.raises(ValueError):
        create_game_update_proposal(game_manager, game.pk, bad_changes)


@pytest.mark.django_db
@pytest.mark.security
def test_create_proposal_rejects_duplicate_title_duplicate_file_bad_id_and_unauth(game_manager, ux_analyst, adult_member):
    g1 = make_game(title='遊戲一', game_file='2048.html')
    g2 = make_game(title='遊戲二', game_file='')

    with pytest.raises(ValueError):
        create_game_update_proposal(game_manager, g2.pk, {'title': '遊戲一'})
    with pytest.raises(ValueError):
        create_game_update_proposal(game_manager, g2.pk, {'game_file': '2048.html'})
    with pytest.raises(ValueError):
        create_game_update_proposal(game_manager, 1.9, {'tags': '益智'})
    with pytest.raises(ValueError):
        create_game_update_proposal(game_manager, 99999, {'tags': '益智'})
    with pytest.raises(ValueError):
        create_game_update_proposal(game_manager, g1.pk, {'tags': '益智'}, reason='bad\x00reason')

    with pytest.raises(PermissionError):
        create_game_update_proposal(adult_member, g1.pk, {'tags': '益智'})
    with pytest.raises(PermissionError):
        create_game_update_proposal(ux_analyst, g1.pk, {'tags': '益智'})


@pytest.mark.django_db
def test_create_proposal_noop_when_values_unchanged_and_warnings_for_downgrade_and_mount(game_manager):
    g_high = make_game(title='高齡預覽', rating_level=12, rating_label='12+ 輔12級', tags='原標籤', game_file='')

    prop_none, info = create_game_update_proposal(game_manager, g_high.pk, {'tags': '原標籤'})
    assert prop_none is None
    assert info['no_op'] is True

    # Downgrade rating (<12) + mount allowlisted file + update metadata fields
    prop, card = create_game_update_proposal(
        game_manager,
        g_high.pk,
        {
            'rating_level': 6,
            'game_file': '2048.html',
            'en_title': 'New EN',
            'category': '動腦益智',
            'players': '單人',
            'description': '新介紹',
            'controls_type': 'PUZZLE_SLIDE',
            'cover_gradient': 'linear-gradient(135deg,#0ea5e9,#6366f1)',
            'rating_desc': '保護級說明',
        },
    )
    assert prop is not None
    assert card['risk_level'] == 'elevated'
    assert any('解除 12+/18+' in w for w in card['warnings'])
    assert any('掛載白名單沙盒檔案' in w for w in card['warnings'])

    # Switch game_file from one valid asset to another + same-side rating change (0 -> 6)
    g_low = make_game(title='低齡可玩', rating_level=0, rating_label='0+ 普通級', game_file='rolling_ball.html')
    _, card2 = create_game_update_proposal(
        game_manager, g_low.pk, {'rating_level': 6, 'game_file': 'ice_and_fire.html'}
    )
    assert any('切換為' in w for w in card2['warnings'])
    assert any('由 0+ 變更為 6+' in w for w in card2['warnings'])


@pytest.mark.django_db
@pytest.mark.security
def test_offline_chat_proposal_creates_pending_card_without_mutating_game(guest_client, game_manager):
    game = make_game(rating_level=0, rating_label='0+ 普通級', game_file='2048.html', tags='益智')
    guest_client.force_login(game_manager)
    r = guest_client.post(
        '/admin/api/agent/chat/',
        {
            'message': '分級改為 12+ 並設為僅預覽，標籤改為 經典數字,益智',
            'stream': False,
            'force_local': True,
            'context_key': f'game_changeform:{game.pk}',
            'page_context': {'page_scope': 'game_changeform', 'game_id': game.pk},
        },
        content_type='application/json',
    )
    assert r.status_code == 200
    body = r.json()
    assert body['ok'] is True
    assert len(body['proposals']) == 1
    card = body['proposals'][0]
    assert card['risk_level'] == 'elevated'
    assert card['status'] == 'pending'
    assert len(card['warnings']) >= 2

    # Game must NOT be mutated before human confirmation
    game.refresh_from_db()
    assert game.rating_level == 0
    assert game.game_file == '2048.html'


@pytest.mark.django_db
@pytest.mark.security
def test_commit_proposal_enforces_owner_csrf_permission_and_writes_dual_audit(guest_client, game_manager, superuser):
    game = make_game(rating_level=0, rating_label='0+ 普通級', game_file='2048.html', tags='益智')
    prop, _ = create_game_update_proposal(
        game_manager, game.pk, {'rating_level': 12, 'game_file': '', 'tags': '經典數字,益智'}
    )

    # Wrong admin cannot commit (403)
    guest_client.force_login(superuser)
    assert guest_client.post(f'/admin/api/agent/proposals/{prop.pk}/commit/', {}, content_type='application/json').status_code == 403

    # CSRF enforced on commit
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(game_manager)
    assert csrf_client.post(f'/admin/api/agent/proposals/{prop.pk}/commit/', {}, content_type='application/json').status_code == 403

    # Revoked change_game blocks commit (403)
    change_perm = Permission.objects.get(content_type__app_label='games', codename='change_game')
    game_manager.user_permissions.remove(change_perm)
    guest_client.force_login(game_manager)
    assert guest_client.post(f'/admin/api/agent/proposals/{prop.pk}/commit/', {}, content_type='application/json').status_code == 403
    game_manager.user_permissions.add(change_perm)
    guest_client.force_login(game_manager)

    # Commit succeeds atomically & writes dual audit
    r_ok = guest_client.post(f'/admin/api/agent/proposals/{prop.pk}/commit/', {}, content_type='application/json')
    assert r_ok.status_code == 200
    assert r_ok.json()['ok'] is True
    game.refresh_from_db()
    assert game.rating_level == 12
    assert game.rating_label == '12+ 輔12級'
    assert game.game_file == ''
    assert game.tags == '經典數字,益智'

    prop.refresh_from_db()
    assert prop.status == 'committed'
    latest_log = LogEntry.objects.filter(object_id=str(game.pk), action_flag=CHANGE).order_by('-action_time').first()
    assert latest_log is not None
    assert f'經由 AI 提案 #{prop.pk} 確認修改' in latest_log.get_change_message()

    # Replay returns 409
    assert guest_client.post(f'/admin/api/agent/proposals/{prop.pk}/commit/', {}, content_type='application/json').status_code == 409


@pytest.mark.django_db
@pytest.mark.security
def test_commit_proposal_occ_conflict_ttl_expiry_deleted_game_and_bigint_404(guest_client, game_manager, adult_member):
    game = make_game(title='OCC測試', tags='原標籤', game_file='')
    guest_client.force_login(game_manager)

    # Bigint proposal ID -> 404
    assert guest_client.post('/admin/api/agent/proposals/99999999999999999999999999999/commit/', {}, content_type='application/json').status_code == 404
    assert commit_game_proposal(adult_member, 1)[0] == 403
    assert commit_game_proposal(game_manager, 99999)[0] == 404

    # OCC base_hash conflict -> 409
    p_occ, _ = create_game_update_proposal(game_manager, game.pk, {'tags': '太空,射擊'})
    game.description = '另一分頁手動修改'
    game.save(update_fields=['description'])
    assert guest_client.post(f'/admin/api/agent/proposals/{p_occ.pk}/commit/', {}, content_type='application/json').status_code == 409
    p_occ.refresh_from_db()
    assert p_occ.status == 'conflict'

    # TTL expired -> 410
    p_exp, _ = create_game_update_proposal(game_manager, game.pk, {'tags': '過期測試'})
    AdminActionProposal.objects.filter(pk=p_exp.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    assert guest_client.post(f'/admin/api/agent/proposals/{p_exp.pk}/commit/', {}, content_type='application/json').status_code == 410
    p_exp.refresh_from_db()
    assert p_exp.status == 'expired'

    # Deleted target game -> 404 & status='conflict'
    p_del, _ = create_game_update_proposal(game_manager, game.pk, {'tags': '刪除測試'})
    game.delete()
    code, _ = commit_game_proposal(game_manager, p_del.pk)
    assert code == 404
    p_del.refresh_from_db()
    assert p_del.status == 'conflict'


@pytest.mark.django_db
@pytest.mark.security
def test_reject_proposal_cancels_enforces_owner_and_ttl(guest_client, game_manager, superuser, adult_member):
    game = make_game(tags='射擊', game_file='')
    guest_client.force_login(game_manager)

    assert reject_game_proposal(adult_member, 1)[0] == 403
    assert reject_game_proposal(game_manager, 'bad')[0] == 404
    assert reject_game_proposal(game_manager, 99999)[0] == 404

    p_rej, _ = create_game_update_proposal(game_manager, game.pk, {'tags': '將被取消'})
    assert reject_game_proposal(superuser, p_rej.pk)[0] == 403

    r_rej = guest_client.post(f'/admin/api/agent/proposals/{p_rej.pk}/reject/', {}, content_type='application/json')
    assert r_rej.status_code == 200
    p_rej.refresh_from_db()
    assert p_rej.status == 'rejected'
    game.refresh_from_db()
    assert game.tags == '射擊'
    assert reject_game_proposal(game_manager, p_rej.pk)[0] == 409

    # Expired proposal reject returns 410
    p_exp, _ = create_game_update_proposal(game_manager, game.pk, {'tags': '過期取消'})
    AdminActionProposal.objects.filter(pk=p_exp.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    assert guest_client.post(f'/admin/api/agent/proposals/{p_exp.pk}/reject/', {}, content_type='application/json').status_code == 410
    p_exp.refresh_from_db()
    assert p_exp.status == 'expired'


@pytest.mark.django_db
@pytest.mark.security
def test_game_changeform_propose_tool_locks_target_game_id_and_audit_is_readonly(guest_client, game_manager, superuser):
    g1 = make_game(title='鎖定目標', game_file='2048.html')
    g2 = make_game(title='另一遊戲', game_file='')
    form_ctx = AgentContext(user=game_manager, page_scope='game_changeform', game_id=g1.pk)
    propose_tool = get_tools_for_context(form_ctx)['propose_game_update']

    before_count = AdminActionProposal.objects.count()
    cross_res = propose_tool.handler(form_ctx, {'game_id': g2.pk, 'changes': {'tags': '越權'}})
    assert 'error' in cross_res.data
    assert f'#{g1.pk}' in cross_res.data['error']
    assert AdminActionProposal.objects.count() == before_count

    prop, _ = create_game_update_proposal(game_manager, g1.pk, {'tags': '唯讀測試'})
    guest_client.force_login(superuser)
    assert guest_client.get('/admin/games/adminactionproposal/').status_code == 200
    assert guest_client.get('/admin/games/adminactionproposal/add/').status_code == 403
    assert guest_client.get(f'/admin/games/adminactionproposal/{prop.pk}/delete/').status_code == 403
