"""The tempo routes, against the FakeGateway: a tapped beat (POST /api/groups/{coord}/beat), the
hub's settings (GET and PATCH /api/settings), and the tempos the state then carries."""

import time
from collections.abc import Callable
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from sonos_hub import tempo
from sonos_hub.api import create_app
from sonos_hub.main import build_app
from sonos_hub.model import QueueItem
from sonos_hub.tempo import TEMPO_LOOKUP

STREAM = "http://radio.example.com/live"


def _group(client: TestClient, coord: str) -> dict[str, Any]:
    return next(
        g for g in client.get("/api/state").json()["groups"] if g["coordinator_uuid"] == coord
    )


def _tempo(client: TestClient, coord: str) -> tuple[object, object, object]:
    group = _group(client, coord)
    return group["bpm"], group["beat_phase_s"], group["tempo_source"]


def _play_station(client: TestClient, coord: str) -> None:
    """Play a radio station on the group: a track with a URI and no artist (nothing to look up)."""
    station = client.post("/api/stations", json={"name": "Example Radio", "url": STREAM}).json()
    assert (
        client.post(f"/api/groups/{coord}/station", json={"id": station["id"]}).status_code == 204
    )


def _until(condition: Callable[[], bool], timeout: float = 3) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.02)


# -- a tapped beat -------------------------------------------------------------------------------

DAY = 86_400
_LEFT_OUT = object()


def _beat(bpm: float = 120, **change: object) -> dict[str, object]:
    """A beat body: `bpm`, and a beat just now by the hub's clock; `change` overrides either, or
    leaves it out (_LEFT_OUT)."""
    body = {"bpm": bpm, "beat_epoch": time.time()} | change
    return {k: v for k, v in body.items() if v is not _LEFT_OUT}


def _locked_to(group: dict[str, Any], beat_epoch: float) -> bool:
    """Whether the group's beat, as a screen works it out from the reading, falls on
    `beat_epoch` by the hub's clock, to the millisecond."""
    period = 60 / group["bpm"]
    lock = group["beat_phase_s"] - group["position_s"] + group["position_at"]
    off = (lock - beat_epoch) % period
    return min(off, period - off) < 0.001


def test_a_tapped_beat_is_204_and_the_group_then_follows_it(client, ids):
    patio = ids["Patio"]
    _play_station(client, patio)
    assert _tempo(client, patio) == (None, None, None)
    body = _beat(120)
    assert client.post(f"/api/groups/{patio}/beat", json=body).status_code == 204
    group = _group(client, patio)  # refreshed before the 204
    assert (group["bpm"], group["tempo_source"]) == (120.0, "tap")
    assert _locked_to(group, body["beat_epoch"])
    assert _tempo(client, ids["Living Room"]) == (None, None, None)


def test_a_beat_tapped_on_a_member_room_is_its_groups(client, ids):
    living = ids["Living Room"]
    _play_station(client, living)
    body = _beat(96.5)
    assert client.post(f"/api/groups/{ids['Den']}/beat", json=body).status_code == 204
    group = _group(client, living)
    assert (group["bpm"], group["tempo_source"]) == (96.5, "tap")
    assert _locked_to(group, body["beat_epoch"])


def test_a_beat_for_a_group_whose_track_has_no_uri_is_409(client, ids):
    r = client.post(f"/api/groups/{ids['Patio']}/beat", json=_beat())
    assert (r.status_code, r.json()) == (409, {"error": "no_track"})


def test_a_beat_for_an_unknown_room_is_404(client):
    r = client.post("/api/groups/RINCON_NOPE/beat", json=_beat())
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})


@pytest.mark.parametrize(
    "change",
    [
        {"bpm": 39},
        {"bpm": 251},
        {"bpm": 39.99},
        {"bpm": "120"},
        {"bpm": True},
        {"bpm": _LEFT_OUT},
        {"beat_epoch": _LEFT_OUT},
        {"beat_epoch": None},
        {"beat_epoch": "1800000000"},
        {"beat_epoch": True},
        {"beat_epoch": 0},
    ],
)
def test_a_beat_out_of_range_or_malformed_is_422(client, ids, change):
    _play_station(client, ids["Patio"])
    body = _beat(**change)
    assert client.post(f"/api/groups/{ids['Patio']}/beat", json=body).status_code == 422


@pytest.mark.parametrize("off", [-DAY - 60, DAY + 60])
def test_a_beat_more_than_a_day_from_now_is_422(client, ids, off):
    _play_station(client, ids["Patio"])
    body = _beat(beat_epoch=time.time() + off)
    assert client.post(f"/api/groups/{ids['Patio']}/beat", json=body).status_code == 422


@pytest.mark.parametrize("off", [-60, 60])
def test_a_beat_by_a_clock_a_little_off_is_taken(client, ids, off):
    _play_station(client, ids["Patio"])
    body = _beat(beat_epoch=time.time() + off)
    assert client.post(f"/api/groups/{ids['Patio']}/beat", json=body).status_code == 204


@pytest.mark.parametrize(
    "raw", [b'{"bpm": 120, "beat_epoch": Infinity}', b'{"bpm": NaN, "beat_epoch": 1800000000}']
)
def test_a_beat_that_is_no_finite_number_is_422(client, ids, raw):
    # A tap's phase goes out in every state message: JSON has no Infinity or NaN.
    _play_station(client, ids["Patio"])
    r = client.post(
        f"/api/groups/{ids['Patio']}/beat",
        content=raw,
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422


@pytest.mark.parametrize("bpm", [40, 250])
def test_a_beat_at_either_end_of_the_range_is_taken(client, ids, bpm):
    _play_station(client, ids["Patio"])
    r = client.post(f"/api/groups/{ids['Patio']}/beat", json=_beat(bpm))
    assert r.status_code == 204


# -- the hub's settings --------------------------------------------------------------------------


def test_tempo_lookup_is_on_by_default_and_there_is_no_secure_address(client):
    assert client.get("/api/settings").json() == {"tempo_lookup": True, "secure_url": None}


def test_the_secure_address_is_read_from_the_environment_and_only_read(settings, fake, store):
    # SONOS_HUB_SECURE_URL: where INSTALL sends a browser that opened the hub over plain http.
    settings = settings.model_copy(update={"secure_url": "https://sonos.home.example.com"})
    with TestClient(create_app(fake, store, settings)) as c:
        expected = {"tempo_lookup": True, "secure_url": "https://sonos.home.example.com"}
        assert c.get("/api/settings").json() == expected
        r = c.patch("/api/settings", json={"secure_url": "https://evil.example"})
        assert r.status_code == 422
        assert c.get("/api/settings").json() == expected


def test_patch_turns_tempo_lookup_off_and_on_and_the_state_follows(
    settings, fake, store, ids, read_once
):
    lookup = Mock(return_value=132.0)
    patio = ids["Patio"]
    with TestClient(create_app(fake, store, settings, tempo_lookup=lookup)) as c:
        _play_song(read_once(c), fake, patio)
        _until(lambda: _tempo(c, patio) == (132.0, None, "deezer"))
        assert c.patch("/api/settings", json={"tempo_lookup": False}).status_code == 204
        assert c.get("/api/settings").json()["tempo_lookup"] is False
        assert store.setting(TEMPO_LOOKUP) == "false"
        assert _tempo(c, patio) == (None, None, None)  # refreshed before the 204
        assert c.patch("/api/settings", json={"tempo_lookup": True}).status_code == 204
        assert c.get("/api/settings").json()["tempo_lookup"] is True
        assert _tempo(c, patio) == (132.0, None, "deezer")


def test_a_beat_tapped_with_tempo_lookup_off_is_taken_and_shown(client, ids):
    patio = ids["Patio"]
    _play_station(client, patio)
    client.patch("/api/settings", json={"tempo_lookup": False})
    body = _beat(120)
    assert client.post(f"/api/groups/{patio}/beat", json=body).status_code == 204
    group = _group(client, patio)
    assert (group["bpm"], group["tempo_source"]) == (120.0, "tap")
    assert _locked_to(group, body["beat_epoch"])


def test_an_empty_patch_changes_nothing(client, store):
    client.patch("/api/settings", json={"tempo_lookup": False})
    assert client.patch("/api/settings", json={}).status_code == 204
    assert client.get("/api/settings").json()["tempo_lookup"] is False


@pytest.mark.parametrize(
    "body", [{"tempo_lookup": None}, {"tempo_lookup": "no"}, {"tempo_lookup": 0}, {"other": True}]
)
def test_a_settings_patch_that_is_malformed_is_422(client, body):
    assert client.patch("/api/settings", json=body).status_code == 422
    assert client.get("/api/settings").json()["tempo_lookup"] is True


# -- lookups through the app ---------------------------------------------------------------------


def _play_song(client: TestClient, fake, coord: str) -> None:
    """Play a queue entry with an artist and a title on the group."""
    fake.queues[coord] = [QueueItem(0, "Demo Song 1", "Demo Artist", None, 215)]
    r = client.post(f"/api/groups/{coord}/queue/play", json={"index": 0})
    assert r.status_code == 204


def test_a_song_looked_up_in_the_background_reaches_the_state(
    settings, fake, store, ids, read_once
):
    lookup = Mock(return_value=132.0)
    patio = ids["Patio"]
    with TestClient(create_app(fake, store, settings, tempo_lookup=lookup)) as c:
        _play_song(read_once(c), fake, patio)
        _until(lambda: _tempo(c, patio) == (132.0, None, "deezer"))
    lookup.assert_called_once_with("Demo Artist", "Demo Song 1")


def test_nothing_is_looked_up_while_tempo_lookup_is_off(settings, fake, store, ids, read_once):
    lookup = Mock(return_value=132.0)
    patio = ids["Patio"]
    with TestClient(create_app(fake, store, settings, tempo_lookup=lookup)) as c:
        read_once(c).patch("/api/settings", json={"tempo_lookup": False})
        _play_song(c, fake, patio)
        assert c.app.state.tempo.wait_idle()
        assert _tempo(c, patio) == (None, None, None)
    lookup.assert_not_called()


def test_fake_mode_looks_tempos_up_with_no_network(settings, ids, read_once):
    patio = ids["Patio"]  # the placeholder home's, as FAKE mode's own gateway has it
    with TestClient(build_app(settings)) as c:
        _play_song(read_once(c), c.app.state.gateway, patio)
        _until(lambda: _tempo(c, patio) == (120.0, None, "deezer"))


def test_the_apps_own_deezer_client_is_closed_at_shutdown(settings, fake, store, monkeypatch):
    made = []

    def http_client() -> httpx.Client:
        made.append(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
        return made[-1]

    monkeypatch.setattr(tempo, "http_client", http_client)
    with TestClient(create_app(fake, store, settings)) as c:
        c.get("/api/health")
        assert not made[0].is_closed
    assert made[0].is_closed
