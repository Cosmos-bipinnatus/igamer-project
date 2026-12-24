from datetime import date
import socket

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client
import pytest

from games.agent_policy import assign_role_permissions
from games.models import Profile

_LOCAL_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1', ''})


def pytest_configure(config):
    engine = settings.DATABASES['default'].get('ENGINE', '')
    if not engine.endswith('sqlite3'):
        pytest.exit(f'Refusing non-SQLite DB during tests: {engine!r}', returncode=2)


@pytest.fixture(autouse=True)
def _clear_cache_and_env(monkeypatch):
    cache.clear()
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _block_outbound_network(monkeypatch):
    orig_connect = socket.socket.connect

    def _guarded_connect(self, address):
        if isinstance(address, tuple) and address and isinstance(address[0], str):
            host = address[0].strip().lower()
            if host not in _LOCAL_HOSTS:
                raise RuntimeError(f'Outbound network connection blocked in tests: {address!r}')
        return orig_connect(self, address)

    monkeypatch.setattr(socket.socket, 'connect', _guarded_connect)


@pytest.fixture
def superuser(db):
    return User.objects.create_superuser('qa_root', 'root@example.com', 'RootPass!!123')


@pytest.fixture
def analyst(db):
    user = User.objects.create_user('qa_analyst', 'analyst@example.com', 'AnalystPass!!123', is_staff=True)
    assign_role_permissions(user, 'ux_analyst')
    return user


@pytest.fixture
def ux_analyst(analyst):
    return analyst


@pytest.fixture
def junior_analyst(db):
    user = User.objects.create_user('qa_junior', 'junior@example.com', 'JuniorPass!!123', is_staff=True)
    assign_role_permissions(user, 'junior_analyst')
    return user


@pytest.fixture
def game_manager(db):
    user = User.objects.create_user('qa_gm', 'gm@example.com', 'GmPass!!123', is_staff=True)
    assign_role_permissions(user, 'game_manager')
    return user


@pytest.fixture
def adult_member(db):
    user = User.objects.create_user('qa_adult', 'adult@example.com', 'AdultPass!!123')
    Profile.objects.create(user=user, birthdate=date(1998, 5, 15))
    return user


@pytest.fixture
def child_member(db):
    user = User.objects.create_user('qa_child', 'child@example.com', 'ChildPass!!123')
    Profile.objects.create(user=user, birthdate=date(2019, 6, 1))
    return user


@pytest.fixture
def guest_client():
    return Client()
