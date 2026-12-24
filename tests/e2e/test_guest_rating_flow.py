from playwright.sync_api import expect
import pytest

from games.models import Game

pytestmark = pytest.mark.e2e


def test_guest_clicking_18_plus_game_shows_login_cta_without_403(e2e_page, live_server, seeded_games):
    game_18 = Game.objects.filter(rating_level__gte=18).first()
    assert game_18 is not None

    access_403s = []
    e2e_page.on(
        'response',
        lambda resp: access_403s.append(resp.url)
        if '/access/' in resp.url and resp.status == 403
        else None,
    )

    e2e_page.goto(live_server.url)
    card = e2e_page.locator('.game-card', has_text=game_18.title).first
    expect(card).to_be_visible()
    card.locator('.btn-primary').click()

    dialog = e2e_page.locator('#ratingDialog')
    expect(dialog).to_be_visible()
    confirm_btn = e2e_page.locator('#confirmPlayBtn')
    expect(confirm_btn).to_have_text('前往登入 / 註冊')
    confirm_btn.click()

    expect(e2e_page.locator('#authDialog')).to_be_visible()
    assert access_403s == []
