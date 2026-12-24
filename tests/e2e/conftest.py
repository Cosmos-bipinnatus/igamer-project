import os

os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')

import io
from urllib.parse import urlparse

from django.conf import settings as django_settings
from django.core.management import call_command
from django.test import Client
import pytest


@pytest.fixture
def seeded_games(transactional_db):
    call_command('seed_games', stdout=io.StringIO())


@pytest.fixture
def login_as():
    def _login(context, user, live_server):
        client = Client()
        client.force_login(user)
        cookie_name = django_settings.SESSION_COOKIE_NAME
        session_cookie = client.cookies[cookie_name].value
        parsed = urlparse(live_server.url)
        context.add_cookies([
            {
                'name': cookie_name,
                'value': session_cookie,
                'domain': parsed.hostname,
                'path': '/',
                'httpOnly': True,
                'sameSite': 'Lax',
            }
        ])
    return _login


@pytest.fixture
def e2e_page(browser, live_server):
    """Isolated Playwright page: blocks all outbound network requests and fails on any local console/page error."""
    context = browser.new_context(viewport={'width': 1280, 'height': 800})
    blocked_urls = []

    def _route_guard(route):
        url = route.request.url
        if url.startswith(live_server.url) or url.startswith('data:') or url.startswith('about:') or url.startswith('blob:'):
            route.continue_()
        else:
            blocked_urls.append(url)
            route.abort()

    context.route('**/*', _route_guard)
    page = context.new_page()

    console_errors = []
    page_errors = []

    def _on_console(msg):
        if msg.type != 'error':
            return
        loc_url = (msg.location or {}).get('url', '')
        text = msg.text or ''
        # Ignore expected net::ERR_FAILED solely caused by our outbound CDN abort guard
        if 'net::ERR_FAILED' in text and loc_url and not loc_url.startswith(live_server.url):
            return
        # Ignore Chromium 161+ unload Permissions-Policy noise emitted by Django contrib.admin's own JS
        if 'Permissions policy violation: unload' in text and '/static/admin/js/admin/RelatedObjectLookups.js' in loc_url:
            return
        console_errors.append(f'{text} ({loc_url})')

    page.on('console', _on_console)
    page.on('pageerror', lambda exc: page_errors.append(str(exc)))

    yield page

    context.close()
    assert page_errors == [], f'Uncaught page errors: {page_errors}'
    assert console_errors == [], f'Console errors: {console_errors}'
