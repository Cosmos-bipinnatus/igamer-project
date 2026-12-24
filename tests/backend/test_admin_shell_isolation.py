from pathlib import Path

from django.contrib.auth.models import Permission, User
import pytest

from tests.factories import make_event, make_feedback, make_game

BASE_DIR = Path(__file__).resolve().parent.parent.parent


@pytest.mark.django_db
@pytest.mark.security
def test_admin_login_and_popup_strictly_isolate_shell_and_ai(guest_client, superuser):
    login_html = guest_client.get('/admin/login/').content.decode('utf-8')
    for forbidden in ('ig-top-nav', 'ig-admin-sidebar', 'ig-module-header', 'id="igAiFab"', 'id="igAiWidget"', 'admin_shell.js'):
        assert forbidden not in login_html

    guest_client.force_login(superuser)
    for popup_url in ('/admin/games/game/?_popup=1', '/admin/games/uievent/?_popup=1'):
        resp = guest_client.get(popup_url)
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        for forbidden in (
            'ig-top-nav',
            'ig-admin-sidebar',
            'ig-module-header',
            'id="igAiFab"',
            'id="igAiWidget"',
            'admin_shell.js',
            'ig-search-filter-bar',
            'ig-header-object-tools',
        ):
            assert forbidden not in html


@pytest.mark.django_db
@pytest.mark.parametrize(
    'url',
    [
        '/admin/dashboard/',
        '/admin/games/game/',
        '/admin/games/profile/',
        '/admin/auth/user/',
        '/admin/games/uievent/',
        '/admin/games/feedback/',
    ],
)
def test_superuser_sees_five_tabs_floating_ai_and_new_tab_frontend_link(guest_client, superuser, url):
    guest_client.force_login(superuser)
    resp = guest_client.get(url)
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')
    assert 'ig-top-nav' in html
    for label in ('營運分析', '遊戲管理', '會員與帳號', '行為事件', '文字回饋'):
        assert label in html
    assert 'id="ig-nav-agent-input"' not in html
    assert 'id="igAiFab"' in html
    assert 'id="igAiWidget"' in html
    assert 'target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html


@pytest.mark.django_db
def test_admin_subtabs_readonly_badges_and_game_changeform_header(guest_client, superuser):
    game = make_game()
    guest_client.force_login(superuser)

    profile_html = guest_client.get('/admin/games/profile/').content.decode('utf-8')
    assert 'ig-subtabs' in profile_html
    assert '會員年齡檔案' in profile_html
    assert '帳號與員工權限' in profile_html
    assert 'ig-subtabs' in guest_client.get('/admin/auth/user/').content.decode('utf-8')

    ev_html = guest_client.get('/admin/games/uievent/').content.decode('utf-8')
    assert '唯讀稽核' in ev_html
    assert 'view=snap_events' in ev_html

    fb_html = guest_client.get('/admin/games/feedback/').content.decode('utf-8')
    assert '唯讀稽核' in fb_html
    assert 'view=snap_feedback' in fb_html

    game_change_html = guest_client.get(f'/admin/games/game/{game.pk}/change/').content.decode('utf-8')
    assert 'ig-module-header' in game_change_html
    assert f'href="/games/{game.pk}/"' in game_change_html
    assert 'target="_blank"' in game_change_html

    add_html = guest_client.get('/admin/games/game/add/').content.decode('utf-8')
    assert '<select name="game_file"' in add_html
    assert 'rolling_ball.html' in add_html


@pytest.mark.django_db
@pytest.mark.security
def test_limited_staff_topbar_and_page_context_flags(guest_client):
    game_only = User.objects.create_user('shell_game_only', 'sgo@example.com', 'GameOnly!!123', is_staff=True)
    game_only.user_permissions.add(Permission.objects.get(codename='view_game'))
    guest_client.force_login(game_only)
    go_html = guest_client.get('/admin/games/game/').content.decode('utf-8')
    nav_start = go_html.index('<nav class="ig-top-nav"')
    nav_end = go_html.index('</nav>', nav_start)
    go_nav = go_html[nav_start:nav_end]
    assert '遊戲管理' in go_nav
    for hidden in ('營運分析', '會員與帳號', '行為事件', '文字回饋'):
        assert hidden not in go_nav
    assert 'href="/admin/games/uievent/"' not in go_html
    assert 'href="/admin/games/feedback/"' not in go_html
    for flag in ('view_analytics: false', 'view_game: true', 'view_uievent: false', 'view_feedback: false', "page_scope: 'game_changelist'"):
        assert flag in go_html

    user_only = User.objects.create_user('shell_user_only', 'suo@example.com', 'UserOnly!!123', is_staff=True)
    user_only.user_permissions.add(Permission.objects.get(codename='view_user'))
    guest_client.force_login(user_only)
    uo_html = guest_client.get('/admin/auth/user/').content.decode('utf-8')
    assert 'href="/admin/auth/user/"' in uo_html
    assert 'href="/admin/games/profile/"' not in uo_html
    assert '會員年齡檔案' not in uo_html
    assert '帳號與員工權限' in uo_html


@pytest.mark.django_db
def test_changelist_inline_dropdown_filters_and_live_phase_badges(guest_client, superuser):
    make_game()
    make_feedback(page_id='home', rating='like', test_phase='live', comment='不錯')
    make_event(event_id='ev-inline-1', event_type='page_view', page_id='home', test_phase='live')

    guest_client.force_login(superuser)

    fb_html = guest_client.get('/admin/games/feedback/?test_phase=live').content.decode('utf-8')
    assert 'ig-search-filter-bar' in fb_html
    assert 'class="ig-filter-select"' in fb_html
    assert 'id="changelist-filter"' not in fb_html
    assert '首頁／遊戲列表' in fb_html
    assert 'ig-badge--green' in fb_html
    assert '一般使用' in fb_html
    for lbl in ('頁面', '評價', '測試階段', '提交時間'):
        assert f'aria-label="依{lbl}篩選"' in fb_html

    ev_html = guest_client.get('/admin/games/uievent/?test_phase=live').content.decode('utf-8')
    assert 'ig-search-filter-bar' in ev_html
    assert 'class="ig-filter-select"' in ev_html
    assert 'id="changelist-filter"' not in ev_html
    assert '進入頁面' in ev_html
    assert 'ig-badge--green' in ev_html
    assert '一般使用' in ev_html
    for lbl in ('事件類型', '頁面', '發生時間', '測試階段'):
        assert f'aria-label="依{lbl}篩選"' in ev_html

    game_html = guest_client.get('/admin/games/game/').content.decode('utf-8')
    assert 'ig-search-filter-bar' in game_html
    assert 'class="ig-filter-select"' in game_html
    assert 'id="changelist-filter"' not in game_html
    assert 'ig-header-object-tools' in game_html
    assert 'class="addlink"' in game_html
    assert '<ul class="object-tools">' not in game_html
    assert '0+ 普通級' in game_html
    for lbl in ('分類', '年齡分級', '遊玩狀態'):
        assert f'aria-label="依{lbl}篩選"' in game_html

    prop_html = guest_client.get('/admin/games/adminactionproposal/').content.decode('utf-8')
    assert '唯讀稽核' in prop_html
    assert 'ig-search-filter-bar' in prop_html
    assert 'id="changelist-filter"' not in prop_html


@pytest.mark.django_db
def test_dashboard_full_width_standalone_modals_and_no_legacy_ui_tokens(guest_client, superuser):
    guest_client.force_login(superuser)
    dash_html = guest_client.get('/admin/dashboard/').content.decode('utf-8')
    for hidden_token in (
        'gemini-3.5-flash-lite',
        'gemini-4-hydrogen',
        'gemini-3.8-flash',
        'igGeminiModelSelect',
        'igThinkingLevelSelect',
        'ig-admin-sidebar',
        'id="nav-sidebar"',
        '嚴格範圍鎖定模式',
        'ig-agent-welcome',
        'id="igAgentPane"',
        'ig-rules-box',
        '規則式 UI/UX 自動診斷',
    ):
        assert hidden_token not in dash_html

    assert 'ig-workspace-pane--full' in dash_html
    widget_start = dash_html.index('id="igAiWidget"')
    widget_end = dash_html.index('</section>', widget_start)
    widget_block = dash_html[widget_start:widget_end]
    assert 'id="igAiHistoryPanel"' not in widget_block
    assert 'id="igAiSettingsPanel"' not in widget_block
    assert 'id="igAiModalBackdrop"' in dash_html
    assert 'id="igAiHistoryPanel" class="ig-ai-float-modal"' in dash_html
    assert 'id="igAiSettingsPanel" class="ig-ai-float-modal"' in dash_html

    for page_url in ('/admin/', '/admin/games/game/'):
        page_html = guest_client.get(page_url, follow=True).content.decode('utf-8')
        assert 'ig-admin-sidebar' not in page_html
        assert 'id="nav-sidebar"' not in page_html


def test_admin_shell_light_theme_tokens_and_no_context_divider():
    dash_js = (BASE_DIR / 'static' / 'dashboard.js').read_text(encoding='utf-8')
    dash_css = (BASE_DIR / 'static' / 'dashboard.css').read_text(encoding='utf-8')
    assert '已切換鎖定範圍' not in dash_js
    assert 'ig-context-divider' not in dash_js
    assert 'ig-context-divider' not in dash_css

    shell_css = (BASE_DIR / 'static' / 'admin_shell.css').read_text(encoding='utf-8')
    assert 'html[data-theme="light"]' in shell_css
    light_block = shell_css.split('html[data-theme="light"] {', 1)[1].split('}', 1)[0]
    assert '--ig-topbar-bg: #ffffff;' in light_block
    assert '--header-bg: #ffffff;' in light_block
    assert '--ig-topbar-fg: #0f172a;' in light_block
    assert 'body.ig-admin-shell.ig-ai-docked #main' in shell_css
    assert 'padding-right: 440px;' in shell_css
