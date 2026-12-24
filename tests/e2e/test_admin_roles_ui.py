from playwright.sync_api import expect
import pytest

pytestmark = pytest.mark.e2e


def test_admin_login_page_hides_ai_fab_and_topbar_tabs(e2e_page, live_server, transactional_db):
    e2e_page.goto(f'{live_server.url}/admin/login/')
    expect(e2e_page.locator('#igAiFab')).to_have_count(0)
    expect(e2e_page.locator('.ig-top-nav')).to_have_count(0)


def test_superuser_sees_five_tabs_and_hidden_ai_widget_has_display_none(e2e_page, live_server, transactional_db, superuser, login_as):
    login_as(e2e_page.context, superuser, live_server)
    e2e_page.goto(f'{live_server.url}/admin/dashboard/')

    tabs = e2e_page.locator('.ig-top-nav .ig-top-tab')
    expect(tabs).to_have_count(5)
    for label in ('營運分析', '遊戲管理', '會員與帳號', '行為事件', '文字回饋'):
        expect(e2e_page.locator('.ig-top-nav')).to_contain_text(label)

    # Hidden widget and floating modals must compute display: none
    for sel in ('#igAiWidget', '#igAiHistoryPanel', '#igAiSettingsPanel', '#igAiModalBackdrop'):
        display = e2e_page.locator(sel).evaluate('el => getComputedStyle(el).display')
        assert display == 'none', f'{sel} expected display: none when hidden, got {display}'


def test_game_manager_sees_only_game_management_tab(e2e_page, live_server, transactional_db, game_manager, login_as):
    login_as(e2e_page.context, game_manager, live_server)
    e2e_page.goto(f'{live_server.url}/admin/games/game/')

    tabs = e2e_page.locator('.ig-top-nav .ig-top-tab')
    expect(tabs).to_have_count(1)
    expect(tabs.first).to_contain_text('遊戲管理')
