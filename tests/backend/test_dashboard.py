from datetime import timedelta

from django.contrib.auth.models import Permission, User
from django.utils import timezone
import pytest

from games.analytics_queries import build_view_fact
from tests.factories import make_event, make_feedback, make_game


@pytest.mark.django_db
def test_dashboard_anonymous_redirects_to_login(guest_client):
    assert guest_client.get('/admin/dashboard/').status_code == 302


@pytest.mark.django_db
def test_dashboard_renders_metrics_and_empty_state(guest_client, superuser):
    guest_client.force_login(superuser)
    empty_resp = guest_client.get('/admin/dashboard/')
    assert empty_resp.status_code == 200
    assert empty_resp.context['total'] == 0

    make_event(event_type='page_duration', page_id='home', data={'visible_ms': 15000})
    make_feedback(page_id='home', rating='like', comment='測試')
    resp = guest_client.get('/admin/dashboard/')
    assert resp.status_code == 200
    assert resp.context['total'] == 1
    assert resp.context['chart_data']['duration']['values'] == [15.0]
    assert resp.context['likes'] == 1


@pytest.mark.django_db
@pytest.mark.security
def test_dashboard_filters_time_range_funnel_and_deidentifies_snapshots(guest_client, superuser):
    game = make_game()
    now = timezone.now()
    make_event(
        event_id='ev-old',
        session_id='secret-session-old',
        seq=1,
        event_type='page_view',
        page_id='home',
        target_id='page',
        occurred_at=now - timedelta(days=20),
        test_phase='peer_test',
    )
    make_event(
        event_id='ev-new-1',
        session_id='secret-session-new',
        seq=1,
        event_type='page_view',
        page_id='home',
        target_id='page',
        occurred_at=now,
        test_phase='peer_test',
    )
    make_event(
        event_id='ev-new-2',
        session_id='secret-session-new',
        seq=2,
        event_type='button_click',
        page_id='home',
        target_id='launch_game',
        occurred_at=now,
        test_phase='peer_test',
        data={'game_id': game.id},
    )
    make_feedback(
        page_id='play',
        rating='dislike',
        test_phase='peer_test',
        comment='聯絡 test.user@example.com 或 0912-345-678 頁面有點暗',
    )

    guest_client.force_login(superuser)
    resp = guest_client.get('/admin/dashboard/?phase=peer_test&range=7d')
    assert resp.status_code == 200
    assert resp.context['total'] == 2
    assert resp.context['chart_data']['funnel']['values'] == [1, 1, 0, 0]

    raw_html = resp.content.decode('utf-8')
    assert 'secret-session-new' not in raw_html
    assert 'ev-new-1' not in raw_html
    assert 'test.user@example.com' not in raw_html
    fb_samples = resp.context['export_summary']['feedback_samples']
    assert '[EMAIL]' in fb_samples[0]['comment']
    assert '[PHONE]' in fb_samples[0]['comment']
    assert 'test.user@example.com' not in fb_samples[0]['comment']


@pytest.mark.django_db
def test_dashboard_phase_live_filter_and_snap_games_controls(guest_client, superuser):
    make_event(event_id='live-1', test_phase='live')
    make_event(event_id='peer-1', test_phase='peer_test')
    make_feedback(rating='like', test_phase='live', comment='新版很順暢')
    make_feedback(rating='dislike', test_phase='peer_test', comment='舊版測試')

    guest_client.force_login(superuser)
    dash = guest_client.get('/admin/dashboard/?phase=live')
    assert dash.status_code == 200
    html = dash.content.decode('utf-8')
    assert 'data-filter-phase="live"' in html
    assert '一般使用' in html
    assert dash.context['total'] == 1
    assert dash.context['likes'] == 1
    assert dash.context['dislikes'] == 0

    games_dash = guest_client.get('/admin/dashboard/?view=snap_games').content.decode('utf-8')
    for token in ('id="igGameHealthFilter"', 'id="igGameCategoryFilter"', 'id="igGameSortSelect"', 'table-scroll--capped'):
        assert token in games_dash


@pytest.mark.django_db
def test_canonical_funnel_fact_excludes_non_sequential_orphan_events():
    now = timezone.now()
    for seq, (ev_t, pg, tgt) in enumerate(
        [
            ('page_view', 'home', 'page'),
            ('button_click', 'home', 'launch_game'),
            ('button_click', 'home', 'confirm_play'),
            ('page_view', 'play', 'page'),
        ],
        start=1,
    ):
        make_event(event_id=f'seq-a-{seq}', session_id='sess-a', seq=seq, event_type=ev_t, page_id=pg, target_id=tgt, occurred_at=now, test_phase='peer_test')

    make_event(event_id='seq-b-1', session_id='sess-b', seq=1, event_type='page_view', page_id='home', target_id='page', occurred_at=now, test_phase='peer_test')
    make_event(event_id='seq-b-2', session_id='sess-b', seq=2, event_type='button_click', page_id='home', target_id='launch_game', occurred_at=now, test_phase='peer_test')
    # Orphan launch without prior visit
    make_event(event_id='seq-c-1', session_id='sess-c', seq=1, event_type='button_click', page_id='play', target_id='launch_game', occurred_at=now, test_phase='peer_test')

    funnel_fact = build_view_fact('funnel', phase='peer_test', time_range='all')
    data = funnel_fact['data']
    assert 'chart' not in data
    rows = data['rows']
    assert [r['unique_sessions'] for r in rows] == [2, 2, 1, 1]
    assert data['headline_metrics']['launch_confirm_drop'] == rows[1]['unique_sessions'] - rows[2]['unique_sessions']


@pytest.mark.django_db
@pytest.mark.security
def test_dashboard_junior_analyst_redacts_feedback_views(guest_client, junior_analyst):
    make_feedback(page_id='home', rating='dislike', comment='秘密倒讚')
    guest_client.force_login(junior_analyst)
    resp = guest_client.get('/admin/dashboard/?view=snap_feedback')
    assert resp.status_code == 200
    assert resp.context['initial_view'] == 'daily'
    assert resp.context['snapshots']['feedback'] == []
    assert resp.context['likes'] == 0
    assert resp.context['dislikes'] == 0
    assert resp.context['chart_data']['feedback']['labels'] == []
    assert '秘密倒讚' not in resp.content.decode('utf-8')


@pytest.mark.django_db
@pytest.mark.security
def test_dashboard_feedback_only_staff_redacts_event_analytics(guest_client):
    make_event(test_phase='peer_test')
    make_feedback(page_id='play', rating='like', test_phase='peer_test', comment='文字回饋內容')
    fb_only = User.objects.create_user('fb_only_dash', 'fbd@example.com', 'FbPass!!123', is_staff=True)
    fb_only.user_permissions.add(Permission.objects.get(content_type__app_label='games', codename='view_feedback'))

    guest_client.force_login(fb_only)
    resp = guest_client.get('/admin/dashboard/')
    assert resp.status_code == 200
    assert resp.context['initial_view'] == 'feedback'
    assert resp.context['can_view_event_analytics'] is False
    assert resp.context['kpis']['total'] is None
    assert resp.context['chart_data']['daily']['labels'] == []
    assert resp.context['snapshots']['games'] == []
    html = resp.content.decode('utf-8')
    assert 'data-panel-id="daily"' not in html
    assert 'data-panel-id="snap_games"' not in html
    assert 'data-panel-id="snap_events"' not in html
    assert 'data-panel-id="feedback"' in html
