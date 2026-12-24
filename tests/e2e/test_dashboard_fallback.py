from playwright.sync_api import expect
import pytest

from tests.factories import make_event, make_feedback

pytestmark = pytest.mark.e2e


def test_dashboard_falls_back_to_chart_tables_when_cdn_blocked(e2e_page, live_server, transactional_db, superuser, login_as):
    make_event(event_type='page_view', page_id='home', test_phase='live')
    make_event(event_type='page_duration', page_id='home', test_phase='live', data={'visible_ms': 12000})
    make_feedback(page_id='home', rating='like', test_phase='live', comment='E2E 測試回饋')

    login_as(e2e_page.context, superuser, live_server)
    e2e_page.goto(f'{live_server.url}/admin/dashboard/')

    # External Chart.js CDN is aborted by e2e_page route guard -> chart-table fallback must render
    tables = e2e_page.locator('table.chart-table')
    expect(tables.first).to_be_visible()
    assert tables.count() >= 1
