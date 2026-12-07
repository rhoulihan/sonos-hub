"""POST /api/rooms/{uuid}/name: a room renamed on the speakers, and in the store's cache."""

import json
from dataclasses import replace

import pytest

from sonos_hub.gateway import NotSupported, PartlyRenamed, SpeakerError

KITCHEN_R = "RINCON_000E58A1B2C701400"  # the right channel, when the fake's Kitchen is a pair


def _rename(client, uuid: str, name: object):
    return client.post(f"/api/rooms/{uuid}/name", json={"name": name})


@pytest.fixture
def paired(fake, ids, monkeypatch):
    """The fake home with Kitchen a stereo pair: KITCHEN_R is one of its speakers, not a room.
    Ask for it before the client, so the hub's first reading has the pair."""
    real = fake.snapshot

    def snapshot(probe_down: bool = False):
        state = real(probe_down)
        kitchen = state.rooms[ids["Kitchen"]]
        pair = replace(kitchen, member_uuids=(kitchen.uuid, KITCHEN_R))
        return replace(state, rooms=state.rooms | {kitchen.uuid: pair})

    monkeypatch.setattr(fake, "snapshot", snapshot)


def test_rename_204_and_the_state_has_the_new_name_without_waiting_for_an_event(
    deaf_client, ids, fake
):
    patio = ids["Patio"]
    r = _rename(deaf_client, patio, "Garden")
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [("rename_room", patio, "Garden")]
    assert deaf_client.get("/api/state").json()["rooms"][patio]["name"] == "Garden"


def test_the_name_is_trimmed(client, ids, fake):
    assert _rename(client, ids["Patio"], "  Garden \t").status_code == 204
    assert fake.calls == [("rename_room", ids["Patio"], "Garden")]


@pytest.mark.parametrize(
    "name",
    ["G" * 30, "☕" * 30, "Tom & Jerry's <Den>", "Kitchen"],  # characters, not bytes, count
    ids=["30-letters", "30-emoji", "markup", "another-rooms-name"],
)
def test_any_name_of_1_to_30_characters_is_taken(client, ids, fake, name):
    assert _rename(client, ids["Patio"], name).status_code == 204
    assert fake.calls == [("rename_room", ids["Patio"], name)]


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": " \t "},
        {"name": "G" * 31},
        {"name": " " + "G" * 31 + " "},
        {"name": "Gar\nden"},
        {"name": "Gar\tden"},
        {"name": "Gar\x00den"},
        {"name": "Gar\x7fden"},  # DEL
        {"name": "Gar\x9bden"},  # a C1 control character
        {"name": "Gar\ud800den"},  # half a surrogate pair: no character at all
        {"name": None},
        {"name": 5},
        {},
    ],
)
def test_an_invalid_name_is_422_on_the_name_and_nothing_is_renamed(client, ids, fake, body):
    # json.dumps escapes the lone surrogate as JSON may ("\ud800"): httpx can't send it raw.
    headers = {"Content-Type": "application/json"}
    r = client.post(f"/api/rooms/{ids['Patio']}/name", content=json.dumps(body), headers=headers)
    assert r.status_code == 422
    assert [e["loc"] for e in r.json()["detail"]] == [["body", "name"]]
    assert fake.calls == []


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("", "string_too_short"),
        ("G" * 31, "string_too_long"),
        ("Gar\tden", "control_characters"),
        ("Gar\ud800den", "string_unicode"),  # half a surrogate pair
    ],
)
def test_a_422_says_which_rule_the_name_breaks(client, ids, name, kind):
    headers = {"Content-Type": "application/json"}
    body = json.dumps({"name": name})
    r = client.post(f"/api/rooms/{ids['Patio']}/name", content=body, headers=headers)
    assert [e["type"] for e in r.json()["detail"]] == [kind]


def test_unknown_room_404(client, fake):
    r = _rename(client, "RINCON_NOPE", "Garden")
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})
    assert fake.calls == []


def test_offline_room_503_names_it_and_keeps_its_name(client, ids, fake, store):
    patio = ids["Patio"]
    store.upsert_speaker(patio, "192.168.1.24", "Patio", "Connect:Amp")
    fake.offline.add(patio)
    r = _rename(client, patio, "Garden")
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Patio"})
    state = client.get("/api/state").json()
    assert state["rooms"][patio]["name"] == "Patio" and not state["rooms"][patio]["online"]
    assert store.speaker_rows()[0][2] == "Patio"


def test_a_name_the_speaker_refuses_is_409_and_the_cache_keeps_the_old_one(
    client, ids, fake, store, monkeypatch
):
    patio = ids["Patio"]
    store.upsert_speaker(patio, "192.168.1.24", "Patio", "Connect:Amp")

    def refuse(uuid: str, name: str) -> None:
        raise NotSupported("UPnP Error 402 received: Invalid Args")

    monkeypatch.setattr(fake, "rename_room", refuse)
    r = _rename(client, patio, "Garden")
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})
    assert store.speaker_rows()[0][2] == "Patio"


def test_a_partly_renamed_room_is_502_naming_it(client, ids, fake, monkeypatch):
    def partly(uuid: str, name: str) -> None:
        raise PartlyRenamed("Kitchen")

    monkeypatch.setattr(fake, "rename_room", partly)
    r = _rename(client, ids["Kitchen"], "Cafe")
    assert (r.status_code, r.json()) == (502, {"error": "partly_renamed", "room": "Kitchen"})


@pytest.mark.parametrize(
    "failure",
    [PartlyRenamed("Patio"), SpeakerError("Patio"), NotSupported("refused")],
    ids=["partly-renamed", "unreadable", "refused"],
)
def test_a_failed_rename_reads_the_house_again(deaf_client, ids, fake, monkeypatch, failure):
    """The speakers may have taken the name after all, some of them or all."""
    patio = ids["Patio"]
    rename = fake.rename_room

    def renamed_then_failed(uuid: str, name: str) -> None:
        rename(uuid, name)
        raise failure

    monkeypatch.setattr(fake, "rename_room", renamed_then_failed)
    assert _rename(deaf_client, patio, "Garden").status_code >= 400
    assert deaf_client.get("/api/state").json()["rooms"][patio]["name"] == "Garden"


def test_a_rename_sets_the_cached_name_of_every_speaker_of_the_room(paired, client, ids, store):
    kitchen, den = ids["Kitchen"], ids["Den"]
    store.upsert_speaker(kitchen, "192.168.1.23", "Kitchen", "Play:5")
    store.upsert_speaker(KITCHEN_R, "192.168.1.25", "Kitchen", "Play:5")
    store.upsert_speaker(den, "192.168.1.22", "Den", "Play:3")
    assert _rename(client, kitchen, "Cafe").status_code == 204
    names = {uuid: name for uuid, _, name, _ in store.speaker_rows()}
    assert names == {kitchen: "Cafe", KITCHEN_R: "Cafe", den: "Den"}


def test_a_rename_is_not_counted_as_a_change_to_the_groups_music(client, ids):
    living = ids["Living Room"]
    assert _rename(client, living, "Library").status_code == 204
    assert client.app.state.group_requests.count(living) == 0
