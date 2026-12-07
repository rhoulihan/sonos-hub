from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from sonos_hub.api import create_app
from sonos_hub.config import Settings
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.store import Store


@pytest.fixture
def anyio_backend():
    return "asyncio"  # the StateHub is built on asyncio's loop and queues


@pytest.fixture
def settings(tmp_path):
    # TestClient's requests go to http://testserver: a host name the hub must be told it has.
    return Settings(
        _env_file=None, fake=True, db_path=str(tmp_path / "hub.db"), allowed_hosts="testserver"
    )


@pytest.fixture
def fake():
    return FakeGateway()


@pytest.fixture
def ids(fake):
    """Room name -> uuid for the placeholder home."""
    return {r.name: u for u, r in fake.snapshot().rooms.items()}


@pytest.fixture
def discover(fake):
    """POST /api/discover's search for the test apps: the fake's own home, so no test can scan the
    LAN by accident. A test may set its return_value or side_effect."""
    return Mock(wraps=fake.discover)


@pytest.fixture
def store(settings):
    s = Store(settings.db_path)
    yield s
    s.close()


@pytest.fixture
def client(settings, fake, store, discover):
    app = create_app(gateway=fake, store=store, settings=settings, discover_speakers=discover)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def deaf_client(settings, fake, store, discover, monkeypatch):
    """A client whose gateway never reports a change, as if every UPnP event were lost."""
    monkeypatch.setattr(fake, "subscribe", lambda on_change: None)
    app = create_app(gateway=fake, store=store, settings=settings, discover_speakers=discover)
    with TestClient(app) as c:
        yield c
