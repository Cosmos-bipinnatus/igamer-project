import pytest

from tests.factories import make_game


@pytest.mark.django_db
def test_home_renders_shell_with_games_data(guest_client):
    make_game(title='測試遊戲', en_title='Test', category='休閒趣味', rating_level=18, rating_label='18+ 限制級', game_file='')
    resp = guest_client.get('/')
    assert resp.status_code == 200
    assert resp.context['games_data'][0]['title'] == '測試遊戲'
    assert 'games-data' in resp.content.decode('utf-8')


@pytest.mark.django_db
def test_frontend_home_removes_homework_ui_and_injects_live_phase_for_guest(guest_client):
    make_game(title='測試方塊', game_file='')
    resp = guest_client.get('/')
    html = resp.content.decode('utf-8')
    for removed in ('trackingPanel', 'trackStart', 'UI Redesign', '僅作示範'):
        assert removed not in html
    assert 'IGAMER_TRACK_PHASE = "live"' in html
    assert 'siteFeedbackForm' in html
    assert '匿名統計頁面瀏覽與互動操作' in html


@pytest.mark.django_db
def test_frontend_injects_live_phase_for_member_and_self_test_for_staff(guest_client, adult_member, superuser):
    game = make_game(title='測試方塊', game_file='')

    guest_client.force_login(adult_member)
    resp_member = guest_client.get('/')
    assert 'IGAMER_TRACK_PHASE = "live"' in resp_member.content.decode('utf-8')
    assert resp_member.context['viewer_data']['is_staff'] is False

    guest_client.force_login(superuser)
    for url in ('/', f'/games/{game.pk}/', f'/games/{game.pk}/play/'):
        resp_staff = guest_client.get(url)
        assert resp_staff.status_code == 200
        assert 'IGAMER_TRACK_PHASE = "self_test"' in resp_staff.content.decode('utf-8')
    assert guest_client.get('/').context['viewer_data']['is_staff'] is True


@pytest.mark.django_db
def test_api_games_filters_by_query_and_category(guest_client):
    make_game(title='測試遊戲', en_title='Test', category='休閒趣味', game_file='')
    make_game(title='其他遊戲', en_title='Other', category='動腦益智', game_file='')
    resp = guest_client.get('/api/games/?q=測試&category=休閒趣味')
    assert resp.status_code == 200
    games = resp.json()['games']
    assert len(games) == 1
    assert games[0]['title'] == '測試遊戲'


@pytest.mark.django_db
@pytest.mark.parametrize('sort_param', ['rating', 'age', 'score'])
def test_api_games_supports_sort_options(guest_client, sort_param):
    make_game(title='低齡高分', rating_level=0, rating_label='0+ 普通級', score=4.9, game_file='')
    make_game(title='高齡低分', rating_level=18, rating_label='18+ 限制級', score=3.0, game_file='')
    resp = guest_client.get(f'/api/games/?sort={sort_param}')
    assert resp.status_code == 200
    assert len(resp.json()['games']) == 2


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize('endpoint_tpl', ['/games/{pk}/play/', '/api/games/{pk}/access/', '/games/{pk}/frame/'])
def test_restricted_game_blocks_guest_across_all_three_gates(guest_client, endpoint_tpl):
    game = make_game(rating_level=18, rating_label='18+ 限制級', game_file='2048.html')
    resp = guest_client.get(endpoint_tpl.format(pk=game.pk))
    assert resp.status_code == 403


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize('endpoint_tpl', ['/games/{pk}/play/', '/api/games/{pk}/access/', '/games/{pk}/frame/'])
def test_restricted_game_blocks_underage_member_across_all_three_gates(guest_client, child_member, endpoint_tpl):
    game = make_game(rating_level=12, rating_label='12+ 輔12級', game_file='2048.html')
    guest_client.force_login(child_member)
    resp = guest_client.get(endpoint_tpl.format(pk=game.pk))
    assert resp.status_code == 403


@pytest.mark.django_db
@pytest.mark.security
@pytest.mark.parametrize('endpoint_tpl', ['/games/{pk}/play/', '/api/games/{pk}/access/', '/games/{pk}/frame/'])
def test_restricted_game_allows_adult_member_across_all_three_gates(guest_client, adult_member, endpoint_tpl):
    game = make_game(rating_level=18, rating_label='18+ 限制級', game_file='2048.html')
    guest_client.force_login(adult_member)
    resp = guest_client.get(endpoint_tpl.format(pk=game.pk))
    assert resp.status_code == 200


@pytest.mark.django_db
def test_api_access_returns_json_404_for_missing_game(guest_client):
    resp = guest_client.get('/api/games/99999/access/')
    assert resp.status_code == 404
    assert 'application/json' in resp['Content-Type']
    assert resp.json()['allowed'] is False
