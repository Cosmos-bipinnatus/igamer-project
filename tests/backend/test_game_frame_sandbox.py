import io

from django.core.management import call_command
import pytest

from games.constants import ALLOWED_GAME_FILES
from games.models import Game
from tests.factories import make_game


@pytest.mark.django_db
@pytest.mark.security
def test_game_frame_sets_csp_no_store_and_sameorigin(guest_client):
    game = make_game(rating_level=0, rating_label='0+ 普通級', game_file='2048.html')
    resp = guest_client.get(f'/games/{game.pk}/frame/')
    assert resp.status_code == 200
    assert 'Content-Security-Policy' in resp
    assert "default-src 'none'" in resp['Content-Security-Policy']
    assert "frame-ancestors 'self'" in resp['Content-Security-Policy']
    assert 'no-store' in resp['Cache-Control']
    assert resp['X-Frame-Options'] == 'SAMEORIGIN'


@pytest.mark.django_db
@pytest.mark.security
def test_game_frame_rejects_preview_or_non_allowlisted_file_with_404(guest_client):
    preview = make_game(rating_level=0, rating_label='0+ 普通級', game_file='')
    assert guest_client.get(f'/games/{preview.pk}/frame/').status_code == 404

    evil = make_game(rating_level=0, rating_label='0+ 普通級', game_file='../secret.html')
    assert guest_client.get(f'/games/{evil.pk}/frame/').status_code == 404


@pytest.mark.django_db
@pytest.mark.security
def test_seeded_playable_games_frame_smoke_and_restricted_gate(guest_client):
    call_command('seed_games', stdout=io.StringIO())
    playable_games = list(Game.objects.filter(game_file__in=ALLOWED_GAME_FILES))
    assert len(playable_games) >= 3

    for game in playable_games:
        resp = guest_client.get(f'/games/{game.pk}/frame/')
        if game.rating_level < 12:
            assert resp.status_code == 200
            assert 'Content-Security-Policy' in resp
            assert resp['X-Frame-Options'] == 'SAMEORIGIN'
        else:
            assert resp.status_code == 403
