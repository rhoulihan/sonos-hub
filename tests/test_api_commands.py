"""REST commands against the FakeGateway: routes, 204s, request validation, the error mapping."""

import pytest

from sonos_hub.gateway import NotSupported, SpeakerError, UnknownItem

# -- the brief's tests -------------------------------------------------------------------------


def test_pause_204(client, ids):
    assert client.post(f"/api/groups/{ids['Living Room']}/pause").status_code == 204


def test_volume_out_of_range_422(client, ids):
    r = client.post(f"/api/rooms/{ids['Patio']}/volume", json={"volume": 101})
    assert r.status_code == 422


def test_unknown_room_404(client):
    r = client.post("/api/rooms/NOPE/mute", json={"muted": True})
    assert r.json() == {"error": "unknown_room"}


def test_offline_503_names_room(client, ids, fake):
    fake.offline.add(ids["Patio"])
    r = client.post(f"/api/groups/{ids['Patio']}/play")
    assert r.status_code == 503 and r.json() == {"error": "unreachable", "room": "Patio"}


def test_join_then_state_shows_one_group(client, ids):
    client.post(f"/api/rooms/{ids['Patio']}/join", json={"coordinator": ids["Living Room"]})
    assert len(client.get("/api/state").json()["groups"]) == 1


# -- every route reaches its gateway method ----------------------------------------------------

LIVING, PATIO = "{Living Room}", "{Patio}"  # filled in from the ids fixture


def _fill(value, ids):
    """`value` with every LIVING/PATIO placeholder replaced by that room's uuid."""
    if isinstance(value, str):
        return {LIVING: ids["Living Room"], PATIO: ids["Patio"]}.get(value, value)
    if isinstance(value, dict):
        return {k: _fill(v, ids) for k, v in value.items()}
    if isinstance(value, tuple):
        return tuple(_fill(v, ids) for v in value)
    return value


@pytest.mark.parametrize(
    ("path", "body", "call"),
    [
        (("groups", LIVING, "play"), None, ("play", LIVING)),
        (("groups", LIVING, "pause"), None, ("pause", LIVING)),
        (("groups", LIVING, "next"), None, ("next", LIVING)),
        (("groups", LIVING, "previous"), None, ("previous", LIVING)),
        (("groups", LIVING, "volume"), {"volume": 35}, ("set_group_volume", LIVING, 35)),
        (("rooms", PATIO, "volume"), {"volume": 0}, ("set_volume", PATIO, 0)),
        (("rooms", PATIO, "volume"), {"volume": 100}, ("set_volume", PATIO, 100)),
        (("rooms", PATIO, "mute"), {"muted": True}, ("set_mute", PATIO, True)),
        (("rooms", PATIO, "join"), {"coordinator": LIVING}, ("join", PATIO, LIVING)),
        (("rooms", LIVING, "unjoin"), None, ("unjoin", LIVING)),
        (("party",), None, ("party",)),
    ],
)
def test_command_route_calls_the_gateway_and_returns_204(client, ids, fake, path, body, call):
    url = "/api/" + "/".join(_fill(path, ids))
    r = client.post(url, json=_fill(body, ids))
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [_fill(call, ids)]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (("rooms", PATIO, "volume"), {"volume": -1}),
        (("groups", LIVING, "volume"), {"volume": 101}),
        (("rooms", PATIO, "volume"), {"volume": "50"}),  # JSON types only
        (("rooms", PATIO, "volume"), {"volume": 50.5}),
        (("rooms", PATIO, "volume"), {}),
        (("rooms", PATIO, "mute"), {"muted": "yes"}),
        (("rooms", PATIO, "join"), {}),
    ],
)
def test_invalid_body_is_422_and_sends_nothing(client, ids, fake, path, body):
    r = client.post("/api/" + "/".join(_fill(path, ids)), json=body)
    assert r.status_code == 422
    assert fake.calls == []


def test_state_is_the_gateway_snapshot(client, fake):
    r = client.get("/api/state")
    assert r.status_code == 200 and r.json() == fake.snapshot().to_dict()


# -- error mapping ------------------------------------------------------------------------------


def test_unknown_group_404(client):
    r = client.post("/api/groups/NOPE/play")
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})


def test_join_to_an_unknown_coordinator_404(client, ids, fake):
    r = client.post(f"/api/rooms/{ids['Patio']}/join", json={"coordinator": "NOPE"})
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})
    assert fake.calls == []


def test_join_to_an_offline_coordinator_names_it(client, ids, fake):
    fake.offline.add(ids["Living Room"])
    r = client.post(f"/api/rooms/{ids['Patio']}/join", json={"coordinator": ids["Living Room"]})
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Living Room"})


def test_offline_room_volume_503(client, ids, fake):
    fake.offline.add(ids["Den"])
    r = client.post(f"/api/rooms/{ids['Den']}/volume", json={"volume": 10})
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Den"})


def test_party_with_a_room_offline_204_and_leaves_it_alone(client, ids, fake):
    living, den = ids["Living Room"], ids["Den"]
    client.post(f"/api/rooms/{den}/unjoin")
    fake.offline.add(den)
    r = client.post("/api/party")
    assert (r.status_code, r.content) == (204, b"")
    groups = {
        g["coordinator_uuid"]: g["room_uuids"] for g in client.get("/api/state").json()["groups"]
    }
    assert groups[den] == [den]
    assert sorted(groups[living]) == sorted(ids[n] for n in ("Living Room", "Kitchen", "Patio"))


def test_party_with_every_room_offline_503(client, ids, fake):
    fake.offline.update(ids.values())
    r = client.post("/api/party")
    assert r.status_code == 503 and r.json()["error"] == "unreachable"


def test_refused_action_409(client, ids, fake, monkeypatch):
    def next_on_radio(coord):
        raise NotSupported("UPnP Error 701 received: Transition not available")

    monkeypatch.setattr(fake, "next", next_on_radio)
    r = client.post(f"/api/groups/{ids['Patio']}/next")
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})


def test_unreadable_reply_502_names_room(client, ids, fake, monkeypatch):
    def unreadable(coord):
        raise SpeakerError("Patio")

    monkeypatch.setattr(fake, "play", unreadable)
    r = client.post(f"/api/groups/{ids['Patio']}/play")
    assert (r.status_code, r.json()) == (502, {"error": "speaker_error", "room": "Patio"})


def test_unknown_item_404(client, ids, fake, monkeypatch):
    def missing(coord):
        raise UnknownItem(7)

    monkeypatch.setattr(fake, "play", missing)
    r = client.post(f"/api/groups/{ids['Patio']}/play")
    assert (r.status_code, r.json()) == (404, {"error": "unknown_item"})
