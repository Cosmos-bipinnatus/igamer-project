from playwright.sync_api import expect
import pytest

from tests.factories import make_game

pytestmark = pytest.mark.e2e


def test_ai_proposal_confirm_card_commits_game_update(e2e_page, live_server, transactional_db, game_manager, login_as):
    game = make_game(title='E2E提案目標', tags='舊標籤', game_file='2048.html')
    login_as(e2e_page.context, game_manager, live_server)
    e2e_page.goto(f'{live_server.url}/admin/games/game/{game.pk}/change/')

    # Open floating AI widget
    e2e_page.locator('#igAiFab').click()
    expect(e2e_page.locator('#igAiWidget')).to_be_visible()

    # Send local-rule proposal command
    e2e_page.locator('#igAiInput').fill('標籤改為 E2E新標籤,益智')
    e2e_page.locator('#igAiSendBtn').click()

    card = e2e_page.locator('.ig-proposal-card').first
    expect(card).to_be_visible(timeout=10000)

    # Database MUST NOT change before human clicks confirm
    game.refresh_from_db()
    assert game.tags == '舊標籤'

    # Click confirm button on proposal card
    confirm_btn = card.locator('.ig-proposal-actions button').first
    expect(confirm_btn).to_be_visible()
    confirm_btn.click()

    expect(card.locator('.ig-proposal-result.ok')).to_be_visible(timeout=10000)
    game.refresh_from_db()
    assert game.tags == 'E2E新標籤,益智'
