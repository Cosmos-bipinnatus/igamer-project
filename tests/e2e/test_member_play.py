from playwright.sync_api import expect
import pytest

from games.models import Game

pytestmark = pytest.mark.e2e


def test_adult_member_can_launch_restricted_game(e2e_page, live_server, seeded_games, adult_member, login_as):
    restricted_playable = Game.objects.filter(rating_level__gte=12).exclude(game_file='').first()
    assert restricted_playable is not None

    login_as(e2e_page.context, adult_member, live_server)
    e2e_page.goto(live_server.url)

    card = e2e_page.locator('.game-card', has_text=restricted_playable.title).first
    expect(card).to_be_visible()
    card.locator('.btn-primary').click()

    expect(e2e_page.locator('#ratingDialog')).to_be_visible()
    confirm_btn = e2e_page.locator('#confirmPlayBtn')
    expect(confirm_btn).to_be_enabled()
    confirm_btn.click()

    e2e_page.wait_for_url(f'**/games/{restricted_playable.pk}/play/')
    expect(e2e_page.locator('#gameIframe')).to_be_visible()


def test_child_member_sees_disabled_button_for_restricted_game(e2e_page, live_server, seeded_games, child_member, login_as):
    restricted = Game.objects.filter(rating_level__gte=12).first()
    assert restricted is not None

    login_as(e2e_page.context, child_member, live_server)
    e2e_page.goto(live_server.url)

    card = e2e_page.locator('.game-card', has_text=restricted.title).first
    expect(card).to_be_visible()
    card.locator('.btn-primary').click()

    expect(e2e_page.locator('#ratingDialog')).to_be_visible()
    confirm_btn = e2e_page.locator('#confirmPlayBtn')
    expect(confirm_btn).to_be_disabled()
    expect(confirm_btn).to_have_text('年齡未達標準')
