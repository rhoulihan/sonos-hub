"""GET, POST, PUT and DELETE /api/alarms: the household's Sonos alarms, read from and written to
the speakers, never kept by the hub. A hub radio station plays as its stream."""

import json
from dataclasses import replace

import pytest

from sonos_hub.gateway import NotSupported, SpeakerError
from sonos_hub.model import AlarmSource

LIVING, PATIO = "RINCON_000E58A1B2C301400", "RINCON_000E58A1B2C601400"
SEEDED = [
    {
        "id": 1,
        "room_uuid": LIVING,
        "start": "07:00",
        "days": ["MO", "TU", "WE", "TH", "FR"],
        "enabled": True,
        "volume": 20,
        "include_linked": False,
        "source": {"kind": "favorite", "id": "FV:2/1", "title": "Morning Jazz"},
        "duration": "01:00",
    },
    {
        "id": 2,
        "room_uuid": PATIO,
        "start": "08:30",
        "days": ["SA", "SU"],
        "enabled": False,
        "volume": 15,
        "include_linked": False,
        "source": {"kind": "chime", "id": None, "title": None},
        "duration": "00:30",
    },
]
BODY = {
    "room_uuid": PATIO,
    "start": "06:15",
    "days": ["WE", "MO"],  # in any order
    "enabled": True,
    "volume": 25,
    "include_linked": True,
    "source": {"kind": "queue"},
    "duration": None,
}


def _send(client, method: str, path: str, body: object):
    # json.dumps, so a body can hold what httpx's json= would refuse or reshape.
    headers = {"Content-Type": "application/json"}
    return client.request(method, path, content=json.dumps(body), headers=headers)


def _listed(client) -> list[dict]:
    r = client.get("/api/alarms")
    assert r.status_code == 200
    return r.json()["alarms"]


def test_the_alarms_as_the_speakers_have_them(client):
    r = client.get("/api/alarms")
    assert (r.status_code, r.json()) == (200, {"alarms": SEEDED, "unreadable": 0})


def test_alarms_the_hub_cannot_read_are_counted_and_the_rest_listed(client, fake):
    fake.unreadable_alarms = 1
    assert client.get("/api/alarms").json() == {"alarms": SEEDED, "unreadable": 1}


def test_a_new_alarm_is_201_with_its_id_and_listed_as_saved(client, fake):
    r = client.post("/api/alarms", json=BODY)
    assert (r.status_code, r.json()) == (201, {"id": 3})
    assert _listed(client)[0] == BODY | {
        "id": 3,
        "days": ["MO", "WE"],
        "source": {"kind": "queue", "id": None, "title": None},
    }
    assert fake.alarm_list[3].source == AlarmSource("queue")


def test_a_change_is_204_and_shows(client):
    body = BODY | {"room_uuid": LIVING, "start": "07:00", "enabled": False, "duration": "00:45"}
    r = client.put("/api/alarms/1", json=body)
    assert (r.status_code, r.content) == (204, b"")
    assert _listed(client)[0] == body | {
        "id": 1,
        "days": ["MO", "WE"],
        "source": {"kind": "queue", "id": None, "title": None},
    }


def test_an_alarm_read_back_unchanged_saves_unchanged(client):
    for alarm in _listed(client):
        assert client.put(f"/api/alarms/{alarm['id']}", json=alarm).status_code == 204
    assert _listed(client) == SEEDED


def test_patch_turns_an_alarm_on_or_off_and_changes_nothing_else(client, fake):
    before = fake.alarm_list[2]
    r = _send(client, "PATCH", "/api/alarms/2", {"enabled": True})
    assert (r.status_code, r.content) == (204, b"")
    assert fake.alarm_list[2] == replace(before, enabled=True)
    assert fake.calls == [("set_alarm_enabled", 2, True)]


@pytest.mark.parametrize(
    "body",
    [{}, {"enabled": None}, {"enabled": "no"}, {"enabled": 0}, {"enabled": True, "volume": 5}],
)
def test_patch_takes_enabled_alone_as_true_or_false(client, fake, body):
    assert _send(client, "PATCH", "/api/alarms/2", body).status_code == 422
    assert fake.calls == []


def test_patching_an_alarm_that_is_gone_is_404(client):
    r = _send(client, "PATCH", "/api/alarms/9", {"enabled": False})
    assert (r.status_code, r.json()) == (404, {"error": "unknown_item"})


def test_delete_is_204_and_the_alarm_is_gone(client):
    assert client.delete("/api/alarms/1").status_code == 204
    assert [a["id"] for a in _listed(client)] == [2]


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [("PUT", "/api/alarms/9", BODY), ("DELETE", "/api/alarms/9", None)],
)
def test_an_alarm_that_is_gone_is_404(client, method, path, body):
    r = client.request(method, path, json=body)
    assert (r.status_code, r.json()) == (404, {"error": "unknown_item"})
    assert _listed(client) == SEEDED


def test_a_favorite_plays_by_its_id_with_its_title(client):
    body = BODY | {"source": {"kind": "favorite", "id": "FV:2/2"}}
    alarm_id = client.post("/api/alarms", json=body).json()["id"]
    (saved,) = (a for a in _listed(client) if a["id"] == alarm_id)
    assert saved["source"] == {"kind": "favorite", "id": "FV:2/2", "title": "Example Radio"}


def test_a_station_plays_as_its_stream_and_reads_back_as_the_station(client, fake):
    station = client.post(
        "/api/stations", json={"name": "Example FM", "url": "http://example.com/live"}
    ).json()
    body = BODY | {"source": {"kind": "station", "id": station["id"]}}
    alarm_id = client.post("/api/alarms", json=body).json()["id"]
    assert fake.alarm_list[alarm_id].source == AlarmSource(
        "stream", uri="http://example.com/live", title="Example FM"
    )
    (saved,) = (a for a in _listed(client) if a["id"] == alarm_id)
    assert saved["source"] == {"kind": "station", "id": station["id"], "title": "Example FM"}

    # Its station deleted, the stream plays on: something the hub has no name for, kept.
    client.delete(f"/api/stations/{station['id']}")
    (saved,) = (a for a in _listed(client) if a["id"] == alarm_id)
    assert saved["source"] == {"kind": "other", "id": None, "title": "Example FM"}
    assert client.put(f"/api/alarms/{alarm_id}", json=saved | {"volume": 5}).status_code == 204
    assert fake.alarm_list[alarm_id].source.uri == "http://example.com/live"


def test_other_keeps_the_source_an_alarm_has(client, fake):
    body = BODY | {"room_uuid": LIVING, "source": {"kind": "other", "title": "ignored"}}
    assert client.put("/api/alarms/1", json=body).status_code == 204
    assert fake.alarm_list[1].source == AlarmSource("favorite", "FV:2/1", title="Morning Jazz")


@pytest.mark.parametrize(
    ("change", "field", "kind"),
    [
        ({"room_uuid": "RINCON_000E58A1B2C901400"}, "room_uuid", "unknown_room"),
        ({"source": {"kind": "favorite", "id": "FV:2/99"}}, "source", "unknown_favorite"),
        ({"source": {"kind": "station", "id": 99}}, "source", "unknown_station"),
        ({"source": {"kind": "other"}}, "source", "nothing_to_keep"),
    ],
)
def test_a_room_or_source_the_hub_does_not_know_is_422_on_its_field(
    client, fake, change, field, kind
):
    r = client.post("/api/alarms", json=BODY | change)
    assert r.status_code == 422
    (detail,) = r.json()["detail"]
    assert (detail["loc"], detail["type"]) == (["body", field], kind)
    assert detail["msg"]
    assert len(fake.alarm_list) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"start": "7:00"},
        {"start": "24:00"},
        {"start": "07:60"},
        {"start": "07:00:00"},
        {"start": None},
        {"duration": "1:00"},
        {"duration": "24:00"},
        {"duration": ""},
        {"days": ["MO", "XX"]},
        {"days": ["MO", "MO"]},
        {"days": "MO"},
        {"volume": 101},
        {"volume": -1},
        {"volume": "50"},  # JSON types only
        {"enabled": "yes"},
        {"include_linked": 1},
        {"room_uuid": ""},
        {"source": {"kind": "spotify"}},
        {"source": {"kind": "favorite"}},
        {"source": {"kind": "favorite", "id": ""}},
        {"source": {"kind": "station", "id": "1"}},
        {"source": "queue"},
    ],
)
def test_an_alarm_out_of_shape_is_422_and_nothing_is_saved(client, fake, change):
    assert _send(client, "POST", "/api/alarms", BODY | change).status_code == 422
    assert _send(client, "PUT", "/api/alarms/1", BODY | change).status_code == 422
    assert fake.calls == []


@pytest.mark.parametrize("missing", ["room_uuid", "start", "days", "volume", "source"])
def test_an_alarm_without_a_field_it_needs_is_422(client, missing):
    body = {k: v for k, v in BODY.items() if k != missing}
    assert client.post("/api/alarms", json=body).status_code == 422


def test_left_out_it_is_on_for_its_room_alone_until_stopped(client, fake):
    body = {k: BODY[k] for k in ("room_uuid", "start", "days", "volume", "source")}
    alarm_id = client.post("/api/alarms", json=body).json()["id"]
    saved = fake.alarm_list[alarm_id]
    assert (saved.enabled, saved.include_linked, saved.duration) == (True, False, None)


@pytest.mark.parametrize("alarm_id", ["x", "-1", "4294967296"])
def test_an_alarm_id_out_of_shape_is_422(client, alarm_id):
    assert client.delete(f"/api/alarms/{alarm_id}").status_code == 422


def test_two_alarms_for_one_room_at_one_time_are_409(client):
    r = client.post("/api/alarms", json=BODY | {"room_uuid": LIVING, "start": "07:00"})
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})


def test_with_every_room_offline_the_alarms_are_503_naming_one(client, fake):
    fake.offline = set(fake.snapshot().rooms)
    for r in (
        client.get("/api/alarms"),
        client.post("/api/alarms", json=BODY),
        client.put("/api/alarms/1", json=BODY),
        client.delete("/api/alarms/1"),
        client.patch("/api/alarms/1", json={"enabled": False}),
    ):
        assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Living Room"})


def test_an_unreadable_alarm_list_is_502(client, fake, monkeypatch):
    def unreadable():
        raise SpeakerError("Den")

    monkeypatch.setattr(fake, "alarms", unreadable)
    r = client.get("/api/alarms")
    assert (r.status_code, r.json()) == (502, {"error": "speaker_error", "room": "Den"})


def test_an_alarm_the_speakers_refuse_is_409(client, fake, monkeypatch):
    def refuse(alarm):
        raise NotSupported("UPnP Error 801")

    monkeypatch.setattr(fake, "save_alarm", refuse)
    r = client.post("/api/alarms", json=BODY)
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})


def test_another_web_page_cannot_change_the_alarms(client, fake):
    evil = {"Origin": "http://evil.example"}
    assert client.post("/api/alarms", json=BODY, headers=evil).status_code == 403
    assert client.put("/api/alarms/1", json=BODY, headers=evil).status_code == 403
    assert client.delete("/api/alarms/1", headers=evil).status_code == 403
    assert client.patch("/api/alarms/1", json={"enabled": False}, headers=evil).status_code == 403
    assert len(fake.alarm_list) == 2 and fake.calls == []
