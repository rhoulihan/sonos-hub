"""GET and PATCH /api/rooms/{uuid}/settings: a room's settings, read from and written to its
speakers, never kept by the hub."""

import json

import pytest

from sonos_hub import gateway as gateway_module
from sonos_hub.gateway import NotSupported, SpeakerError

FLAT = {
    "bass": 0,
    "treble": 0,
    "loudness": True,
    "balance": 0,
    "status_light": True,
    "buttons_locked": False,
}
LINE_IN = {
    "name": "Audio Component",
    "level": 4,
    "autoplay_room_uuid": None,
    "autoplay_volume": None,
    "autoplay_include_linked": False,
    "autoplay_stored_volume": 50,
}
UNREAD = dict.fromkeys(  # autoplay's fields while the hub doesn't offer it
    ("autoplay_room_uuid", "autoplay_volume", "autoplay_include_linked", "autoplay_stored_volume")
)


@pytest.fixture
def autoplay(monkeypatch):
    """As once the owner has checked the autoplay actions' Source against the Sonos app."""
    monkeypatch.setattr(gateway_module, "AUTOPLAY_VERIFIED", True)


@pytest.fixture
def no_autoplay(monkeypatch):
    """As until then: set here, so the tests of it still hold once the constant is flipped."""
    monkeypatch.setattr(gateway_module, "AUTOPLAY_VERIFIED", False)


def _patch(client, uuid: str, body: object):
    # json.dumps, so a body can hold what httpx's json= would refuse or reshape.
    headers = {"Content-Type": "application/json"}
    return client.patch(f"/api/rooms/{uuid}/settings", content=json.dumps(body), headers=headers)


def test_settings_of_a_room_with_and_without_a_line_in(client, ids, autoplay):
    r = client.get(f"/api/rooms/{ids['Patio']}/settings")  # a Connect:Amp
    assert (r.status_code, r.json()) == (200, FLAT | {"line_in": LINE_IN})
    r = client.get(f"/api/rooms/{ids['Den']}/settings")  # a Play:3: no line-in, so none shown
    assert (r.status_code, r.json()) == (200, FLAT | {"line_in": None})


def test_until_autoplay_is_offered_it_reads_null_and_changing_it_is_409(
    client, ids, fake, no_autoplay
):
    patio = ids["Patio"]
    r = client.get(f"/api/rooms/{patio}/settings")
    assert r.json()["line_in"] == LINE_IN | UNREAD
    for line_in in (
        {"autoplay_room_uuid": ids["Den"]},
        {"autoplay_volume": 30},
        {"autoplay_volume": None},
        {"autoplay_include_linked": True},
    ):
        r = _patch(client, patio, {"bass": 3, "line_in": {"level": 6} | line_in})
        assert (r.status_code, r.json()) == (409, {"error": "not_supported"})
    after = client.get(f"/api/rooms/{patio}/settings").json()
    assert (after["bass"], after["line_in"]["level"]) == (0, 4)  # nothing changed
    assert _patch(client, patio, {"line_in": {"level": 6}}).status_code == 204


def test_the_stored_autoplay_volume_cannot_be_patched(client, ids, autoplay):
    r = _patch(client, ids["Patio"], {"line_in": {"autoplay_stored_volume": 30}})
    assert r.status_code == 422


def test_settings_are_not_in_the_state(client):
    assert "bass" not in json.dumps(client.get("/api/state").json())


def test_patch_any_subset_204_and_a_read_shows_it(client, ids, fake, autoplay):
    patio, living = ids["Patio"], ids["Living Room"]
    line_in = {"autoplay_room_uuid": living, "autoplay_volume": 30}
    r = _patch(client, patio, {"treble": -3, "balance": -100, "line_in": line_in})
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls[-1] == (
        "update_room_settings",
        patio,
        {"treble": -3, "balance": -100, "line_in": line_in},  # only what was sent
    )
    after = client.get(f"/api/rooms/{patio}/settings").json()
    stored = {"autoplay_stored_volume": 30}  # the speaker keeps the volume autoplay sets
    assert after == FLAT | {"treble": -3, "balance": -100, "line_in": LINE_IN | line_in | stored}


def test_null_turns_autoplay_off_and_leaves_its_volume_alone(client, ids, fake, autoplay):
    patio = ids["Patio"]
    on = {"autoplay_room_uuid": ids["Den"], "autoplay_volume": 40}
    assert _patch(client, patio, {"line_in": on}).status_code == 204
    off = {"autoplay_room_uuid": None, "autoplay_volume": None}
    assert _patch(client, patio, {"line_in": off}).status_code == 204
    assert fake.calls[-1] == ("update_room_settings", patio, {"line_in": off})
    after = client.get(f"/api/rooms/{patio}/settings").json()["line_in"]
    assert after == LINE_IN | {"autoplay_stored_volume": 40}


@pytest.mark.parametrize(
    "body",
    [
        {"bass": -10, "treble": 10, "balance": 100},
        {"balance": -100},
        {"loudness": False, "status_light": False, "buttons_locked": True},
        {"line_in": {"level": 1}},
        {"line_in": {"level": 10, "autoplay_volume": 0, "autoplay_include_linked": True}},
        {"line_in": {"autoplay_volume": 100}},
        {"line_in": {"name": "  Record Player "}},  # trimmed
        {"line_in": {"name": "R" * 30}},
        {},
        {"line_in": {}},
    ],
    ids=repr,
)
def test_values_at_the_ends_of_their_ranges_are_taken(client, ids, fake, autoplay, body):
    assert _patch(client, ids["Patio"], body).status_code == 204
    if "name" in body.get("line_in", {}):
        name = client.get(f"/api/rooms/{ids['Patio']}/settings").json()["line_in"]["name"]
        assert name == body["line_in"]["name"].strip()


@pytest.mark.parametrize(
    ("body", "loc"),
    [
        ({"bass": 11}, ["body", "bass"]),
        ({"bass": -11}, ["body", "bass"]),
        ({"treble": 11}, ["body", "treble"]),
        ({"treble": -11}, ["body", "treble"]),
        ({"balance": 101}, ["body", "balance"]),
        ({"balance": -101}, ["body", "balance"]),
        ({"bass": 2.5}, ["body", "bass"]),
        ({"bass": "3"}, ["body", "bass"]),  # JSON types only
        ({"bass": None}, ["body", "bass"]),  # null is no bass
        ({"loudness": 1}, ["body", "loudness"]),
        ({"status_light": "on"}, ["body", "status_light"]),
        ({"buttons_locked": None}, ["body", "buttons_locked"]),
        ({"volume": 10}, ["body", "volume"]),  # not a room setting
        ({"line_in": None}, ["body", "line_in"]),
        ({"line_in": {"level": 0}}, ["body", "line_in", "level"]),
        ({"line_in": {"level": 11}}, ["body", "line_in", "level"]),
        ({"line_in": {"level": None}}, ["body", "line_in", "level"]),
        ({"line_in": {"autoplay_volume": 101}}, ["body", "line_in", "autoplay_volume"]),
        ({"line_in": {"autoplay_volume": -1}}, ["body", "line_in", "autoplay_volume"]),
        ({"line_in": {"autoplay_room_uuid": ""}}, ["body", "line_in", "autoplay_room_uuid"]),
        ({"line_in": {"autoplay_room_uuid": "Den"}}, ["body", "line_in", "autoplay_room_uuid"]),
        (
            {"line_in": {"autoplay_include_linked": 0}},
            ["body", "line_in", "autoplay_include_linked"],
        ),
        ({"line_in": {"name": ""}}, ["body", "line_in", "name"]),
        ({"line_in": {"name": "   "}}, ["body", "line_in", "name"]),
        ({"line_in": {"name": "R" * 31}}, ["body", "line_in", "name"]),
        ({"line_in": {"name": "Rec\tord"}}, ["body", "line_in", "name"]),
        ({"line_in": {"name": None}}, ["body", "line_in", "name"]),
        ({"line_in": {"icon": "x"}}, ["body", "line_in", "icon"]),
    ],
    ids=repr,
)
def test_out_of_range_is_422_on_that_field_and_nothing_changes(client, ids, fake, body, loc):
    patio = ids["Patio"]
    before = client.get(f"/api/rooms/{patio}/settings").json()
    r = _patch(client, patio, body)
    assert r.status_code == 422
    assert [e["loc"] for e in r.json()["detail"]] == [loc]
    assert all("input" not in e and "ctx" not in e for e in r.json()["detail"])
    assert client.get(f"/api/rooms/{patio}/settings").json() == before
    assert not [c for c in fake.calls if c[0] == "update_room_settings"]


def test_line_in_for_a_room_without_one_is_409_and_nothing_changes(client, ids, fake):
    den = ids["Den"]
    r = _patch(client, den, {"bass": 3, "line_in": {"level": 5}})
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})
    assert client.get(f"/api/rooms/{den}/settings").json() == FLAT | {"line_in": None}


@pytest.mark.parametrize("method", ["GET", "PATCH"])
def test_unknown_room_404(client, fake, method):
    r = client.request(method, "/api/rooms/RINCON_NOPE/settings", json={"bass": 1})
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})


@pytest.mark.parametrize("method", ["GET", "PATCH"])
def test_offline_room_503_names_it_and_shows_it_offline(deaf_client, ids, fake, method):
    patio = ids["Patio"]
    fake.offline.add(patio)
    r = deaf_client.request(method, f"/api/rooms/{patio}/settings", json={"bass": 1})
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Patio"})
    assert not deaf_client.get("/api/state").json()["rooms"][patio]["online"]


@pytest.mark.parametrize(
    ("failure", "status", "reply"),
    [
        (SpeakerError("Patio"), 502, {"error": "speaker_error", "room": "Patio"}),
        (NotSupported("refused"), 409, {"error": "not_supported"}),
    ],
    ids=["unreadable", "refused"],
)
def test_speaker_failures_map_as_every_command_does(
    client, ids, fake, monkeypatch, failure, status, reply
):
    def fail(*args: object) -> None:
        raise failure

    monkeypatch.setattr(fake, "room_settings", fail)
    monkeypatch.setattr(fake, "update_room_settings", fail)
    patio = ids["Patio"]
    r = client.get(f"/api/rooms/{patio}/settings")
    assert (r.status_code, r.json()) == (status, reply)
    r = _patch(client, patio, {"bass": 1})
    assert (r.status_code, r.json()) == (status, reply)


def test_a_change_from_another_page_must_come_from_the_hub(client, ids):
    r = client.patch(
        f"/api/rooms/{ids['Patio']}/settings",
        json={"bass": 1},
        headers={"Origin": "http://evil.example"},
    )
    assert r.status_code == 403


def test_settings_changes_are_not_counted_as_changes_to_the_groups_music(client, ids):
    living = ids["Living Room"]
    assert _patch(client, living, {"bass": 2}).status_code == 204
    assert client.app.state.group_requests.count(living) == 0
