import time
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from sonos_hub import tempo
from sonos_hub.api import create_app
from sonos_hub.config import Settings
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.store import Store


@pytest.fixture
def anyio_backend():
    return "asyncio"  # the StateHub is built on asyncio's loop and queues


@pytest.fixture(autouse=True)
def no_deezer(monkeypatch):
    """No test can reach Deezer by accident: an app's own tempo client has no network (a test may
    give the app a lookup of its own, or patch tempo.http_client again)."""

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("tests have no network", request=request)

    monkeypatch.setattr(
        tempo, "http_client", lambda: httpx.Client(transport=httpx.MockTransport(offline))
    )


@pytest.fixture
def settings(tmp_path):
    # TestClient's requests go to http://testserver: a host name the hub must be told it has.
    # No Spotify Client ID, even if one is in the environment: no test can reach Spotify.
    return Settings(
        _env_file=None,
        fake=True,
        db_path=str(tmp_path / "hub.db"),
        allowed_hosts="testserver",
        spotify_client_id="",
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


def _read_once(client: TestClient) -> TestClient:
    """`client` once its hub has read the house: it starts serving before that."""
    deadline = time.monotonic() + 2
    while not client.app.state.hub.ready:
        assert time.monotonic() < deadline, "the hub's first reading did not come"
        time.sleep(0.005)
    return client


@pytest.fixture
def read_once():
    """Wait for a started TestClient's first reading: `with ... as c: read_once(c)`."""
    return _read_once


@pytest.fixture
def client(settings, fake, store, discover):
    app = create_app(gateway=fake, store=store, settings=settings, discover_speakers=discover)
    with TestClient(app) as c:
        yield _read_once(c)


@pytest.fixture
def deaf_client(settings, fake, store, discover, monkeypatch):
    """A client whose gateway never reports a change, as if every UPnP event were lost."""
    monkeypatch.setattr(fake, "subscribe", lambda on_change: None)
    app = create_app(gateway=fake, store=store, settings=settings, discover_speakers=discover)
    with TestClient(app) as c:
        yield _read_once(c)
