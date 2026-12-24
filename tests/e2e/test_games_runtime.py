import json
from pathlib import Path

from playwright.sync_api import expect
import pytest

from games.models import Game

pytestmark = pytest.mark.e2e

CATALOG_PATH = Path(__file__).resolve().parent.parent.parent / 'games_assets' / 'catalog.json'
PLAYABLE_ENTRIES = [
    entry
    for entry in json.loads(CATALOG_PATH.read_text(encoding='utf-8')).get('games', [])
    if entry.get('game_file')
]


@pytest.mark.parametrize('entry', PLAYABLE_ENTRIES, ids=[e['slug'] for e in PLAYABLE_ENTRIES])
def test_playable_game_loads_without_errors_and_prevents_page_scroll(
    e2e_page, live_server, seeded_games, adult_member, login_as, entry
):
    game = Game.objects.get(game_file=entry['game_file'])
    login_as(e2e_page.context, adult_member, live_server)

    # Use shorter viewport so outer play page can scroll if arrow/space leaks
    e2e_page.set_viewport_size({'width': 1280, 'height': 600})
    e2e_page.goto(f'{live_server.url}/games/{game.pk}/play/')

    iframe_el = e2e_page.locator('#gameIframe')
    expect(iframe_el).to_be_visible(timeout=10000)
    assert iframe_el.get_attribute('sandbox') == 'allow-scripts'

    # Wait for iframe content to render a canvas or primary element
    frame = e2e_page.frame_locator('#gameIframe')
    expect(frame.locator('canvas, body > *').first).to_be_visible(timeout=10000)

    # Reset outer scroll, focus inside iframe, press ArrowDown & Space, confirm page does not scroll
    e2e_page.evaluate('window.scrollTo(0, 0)')
    box = iframe_el.bounding_box()
    assert box is not None
    e2e_page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    e2e_page.keyboard.press('ArrowDown')
    e2e_page.keyboard.press('Space')
    e2e_page.wait_for_timeout(150)

    scroll_y = e2e_page.evaluate('window.scrollY')
    assert scroll_y == 0, f'Outer page scrolled to y={scroll_y} on ArrowDown/Space in {entry["game_file"]}'
