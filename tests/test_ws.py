"""The app's StateHub wiring: /ws pushes, commands refresh, GET /api/state, startup and shutdown."""

import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from sonos_hub import api
from sonos_hub.api import create_app
from sonos_hub.model import SystemState
from sonos_hub.state_hub import StateHub


def eventually(condition: Callable[[], bool], timeout: float = 2) -> bool:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _without_now(message: dict) -> dict:
    """A state message without its `now` (the hub's clock when it was sent), checked present."""
    assert isinstance(message.pop("now"), float)
    return message


# -- the brief's test --------------------------------------------------------------------------


def test_ws_sends_snapshot_on_connect_and_after_command(client, ids):
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state"
        client.post(f"/api/rooms/{ids['Patio']}/mute", json={"muted": True})
        msg = ws.receive_json()
        assert msg["state"]["rooms"][ids["Patio"]]["muted"] is True


# -- /ws ---------------------------------------------------------------------------------------


def test_ws_first_message_is_the_full_state(client, fake):
    with client.websocket_connect("/ws") as ws:
        message = _without_now(ws.receive_json())
        assert message == {"type": "state", "state": fake.snapshot().to_dict()}


def test_every_state_message_carries_the_hubs_clock_when_it_was_sent(client, ids):
    """So a client can age a reading by the hub's clock, not its own: the first, read before the
    client came, and each change."""
    before = time.time()
    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert before <= first["now"] <= time.time()
        before = time.time()
        client.post(f"/api/rooms/{ids['Patio']}/mute", json={"muted": True})
        pushed = ws.receive_json()
        assert pushed["type"] == "state" and before <= pushed["now"] <= time.time()


def test_ws_pushes_a_change_reported_by_the_gateway(client, ids, fake):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        fake.set_volume(ids["Den"], 42)  # not through the API: like a change made in the Sonos app
        assert ws.receive_json()["state"]["rooms"][ids["Den"]]["volume"] == 42


def test_every_client_gets_the_change(client, ids):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        a.receive_json(), b.receive_json()
        client.post(f"/api/groups/{ids['Patio']}/play")
        for ws in (a, b):
            groups = ws.receive_json()["state"]["groups"]
            patio = next(g for g in groups if g["coordinator_uuid"] == ids["Patio"])
            assert patio["transport"] == "PLAYING"


def test_an_idle_socket_is_pinged(client, monkeypatch):
    """So the client can tell a quiet house from a dead connection."""
    monkeypatch.setattr(api, "WS_PING_S", 0.05)
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state"
        assert ws.receive_json() == {"type": "ping"}
        assert ws.receive_json() == {"type": "ping"}


def test_a_change_still_comes_between_pings(client, ids, monkeypatch):
    monkeypatch.setattr(api, "WS_PING_S", 0.2)
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        client.post(f"/api/rooms/{ids['Patio']}/mute", json={"muted": True})
        assert ws.receive_json()["state"]["rooms"][ids["Patio"]]["muted"] is True


def test_client_that_disconnects_is_unsubscribed(client, monkeypatch):
    hub: StateHub = client.app.state.hub
    subscribed, unsubscribed = [], []
    subscribe, unsubscribe = hub.subscribe, hub.unsubscribe
    monkeypatch.setattr(hub, "subscribe", lambda: subscribed.append(subscribe()) or subscribed[-1])
    monkeypatch.setattr(hub, "unsubscribe", lambda q: unsubscribed.append(q) or unsubscribe(q))
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.close()  # while the hub has nothing to send
        assert eventually(lambda: unsubscribed == subscribed)
    assert len(subscribed) == 1


# -- REST reads and commands go through the hub ------------------------------------------------


def test_state_is_served_from_the_hub_without_asking_the_speakers(client, fake, monkeypatch):
    reads = []
    monkeypatch.setattr(fake, "snapshot", lambda: reads.append(1))
    r = client.get("/api/state")
    assert r.status_code == 200 and r.json() == client.app.state.hub.state.to_dict()
    assert reads == []


def test_command_refreshes_the_state_even_if_the_event_is_lost(deaf_client, ids):
    r = deaf_client.post(f"/api/rooms/{ids['Patio']}/mute", json={"muted": True})
    assert r.status_code == 204
    assert deaf_client.get("/api/state").json()["rooms"][ids["Patio"]]["muted"] is True


def test_unreachable_room_is_shown_offline_by_the_time_of_the_503(deaf_client, ids, fake):
    patio = ids["Patio"]
    fake.offline.add(patio)
    assert deaf_client.post(f"/api/groups/{patio}/play").status_code == 503
    assert deaf_client.get("/api/state").json()["rooms"][patio]["online"] is False


def test_failed_refresh_does_not_mask_the_503(client, ids, fake, monkeypatch, caplog):
    async def broken_refresh():
        raise RuntimeError("snapshot failed")

    monkeypatch.setattr(client.app.state.hub, "refresh", broken_refresh)
    fake.offline.add(ids["Patio"])
    r = client.post(f"/api/groups/{ids['Patio']}/play")
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Patio"})
    assert "snapshot failed" in caplog.text


def test_a_refresh_that_fails_after_a_command_does_not_fail_the_command(
    client, ids, fake, monkeypatch, caplog
):
    """The command reached the speaker: its 204 stands even if the state can't be read."""

    def unreadable(probe_down=False):
        raise ET.ParseError("not well-formed (invalid token): line 1, column 0")

    monkeypatch.setattr(fake, "snapshot", unreadable)
    r = client.post(f"/api/rooms/{ids['Patio']}/volume", json={"volume": 30})
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [("set_volume", ids["Patio"], 30)]
    assert "not well-formed" in caplog.text


# -- lifespan ----------------------------------------------------------------------------------


def test_hub_is_started_with_the_app(client, fake):
    hub = client.app.state.hub
    assert isinstance(hub, StateHub) and hub.state == fake.snapshot()


@pytest.fixture
def slow_first_reading(fake, monkeypatch):
    """The fake's snapshots wait until the test sets the event: every speaker unplugged."""
    release = threading.Event()
    snapshot = fake.snapshot

    def slow(probe_down=False):
        release.wait(5)
        return snapshot()

    monkeypatch.setattr(fake, "snapshot", slow)
    yield release
    release.set()


def test_the_app_serves_at_once_while_the_first_reading_is_slow(
    settings, fake, store, slow_first_reading
):
    started = time.monotonic()
    with TestClient(create_app(gateway=fake, store=store, settings=settings)) as c:
        try:
            assert c.get("/api/health").status_code == 200
            assert time.monotonic() - started < 1
            assert c.get("/api/state").json() == {"rooms": {}, "groups": []}
        finally:
            slow_first_reading.set()


def test_a_socket_opened_before_the_first_reading_gets_it_when_it_comes(
    settings, fake, store, slow_first_reading
):
    """Not an empty house first: the SPA would offer Discover for a house it hasn't read yet."""
    with (
        TestClient(create_app(gateway=fake, store=store, settings=settings)) as c,
        c.websocket_connect("/ws") as ws,
    ):
        slow_first_reading.set()
        message = _without_now(ws.receive_json())
        assert message == {"type": "state", "state": fake.snapshot().to_dict()}


def test_a_house_with_no_speakers_is_still_sent(settings, fake, store, monkeypatch):
    monkeypatch.setattr(fake, "snapshot", lambda probe_down=False: SystemState({}, ()))
    with (
        TestClient(create_app(gateway=fake, store=store, settings=settings)) as c,
        c.websocket_connect("/ws") as ws,
    ):
        message = _without_now(ws.receive_json())
        assert message == {"type": "state", "state": {"rooms": {}, "groups": []}}


def test_shutdown_closes_the_gateway_and_the_store(settings, fake, store, monkeypatch):
    closed = []
    monkeypatch.setattr(fake, "close", lambda: closed.append("gateway"))
    with TestClient(create_app(gateway=fake, store=store, settings=settings)) as c:
        c.get("/api/health")
    assert closed == ["gateway"]
    with pytest.raises(sqlite3.ProgrammingError):
        store.speakers()
