"""POST /api/groups/{coord}/playmode, /crossfade and /sleep: a group's play modes and sleep timer,
set on its coordinator and read back in the state."""

import pytest


def _group(client, coord: str) -> dict:
    return next(
        g for g in client.get("/api/state").json()["groups"] if g["coordinator_uuid"] == coord
    )


def test_the_state_has_each_groups_play_modes(client, ids):
    group = _group(client, ids["Patio"])
    assert {k: group[k] for k in ("shuffle", "repeat", "crossfade", "sleep_remaining_s")} == {
        "shuffle": False,
        "repeat": "off",
        "crossfade": False,
        "sleep_remaining_s": None,
    }


def test_play_mode_crossfade_and_sleep_204_and_the_state_shows_them(client, ids, fake):
    living, den = ids["Living Room"], ids["Den"]
    r = client.post(f"/api/groups/{living}/playmode", json={"shuffle": True, "repeat": "one"})
    assert (r.status_code, r.content) == (204, b"")
    assert client.post(f"/api/groups/{den}/crossfade", json={"on": True}).status_code == 204
    assert client.post(f"/api/groups/{living}/sleep", json={"minutes": 45}).status_code == 204
    group = _group(client, living)
    assert (group["shuffle"], group["repeat"], group["crossfade"]) == (True, "one", True)
    assert 45 * 60 - 5 <= group["sleep_remaining_s"] <= 45 * 60
    assert client.post(f"/api/groups/{living}/sleep", json={"minutes": None}).status_code == 204
    assert _group(client, living)["sleep_remaining_s"] is None
    assert fake.calls == [
        ("set_play_mode", living, True, "one"),
        ("set_crossfade", den, True),
        ("set_sleep_timer", living, 45),
        ("set_sleep_timer", living, None),
    ]


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("playmode", {"shuffle": True}),
        ("playmode", {"repeat": "all"}),
        ("playmode", {"shuffle": "true", "repeat": "all"}),  # JSON types only
        ("playmode", {"shuffle": 1, "repeat": "all"}),
        ("playmode", {"shuffle": False, "repeat": "both"}),
        ("playmode", {"shuffle": False, "repeat": None}),
        ("crossfade", {}),
        ("crossfade", {"on": None}),
        ("crossfade", {"on": "on"}),
        ("sleep", {}),  # null cancels it; nothing at all is no request
        ("sleep", {"minutes": 0}),
        ("sleep", {"minutes": 181}),
        ("sleep", {"minutes": 30.5}),
        ("sleep", {"minutes": "30"}),
        ("sleep", {"minutes": True}),
    ],
    ids=repr,
)
def test_an_invalid_body_is_422_and_sends_nothing(client, ids, fake, route, body):
    r = client.post(f"/api/groups/{ids['Patio']}/{route}", json=body)
    assert r.status_code == 422
    assert fake.calls == []


@pytest.mark.parametrize("minutes", [1, 15, 90, 180])
def test_a_sleep_timer_of_1_to_180_minutes(client, ids, fake, minutes):
    patio = ids["Patio"]
    assert client.post(f"/api/groups/{patio}/sleep", json={"minutes": minutes}).status_code == 204
    assert fake.calls == [("set_sleep_timer", patio, minutes)]


def test_shuffle_or_repeat_on_a_stream_is_409(client, ids, fake):
    patio = ids["Patio"]
    fake.play_uri(patio, "http://example.com/stream", "Example FM", True)
    r = client.post(f"/api/groups/{patio}/playmode", json={"shuffle": True, "repeat": "off"})
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})
    assert client.post(f"/api/groups/{patio}/crossfade", json={"on": True}).status_code == 204


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("playmode", {"shuffle": False, "repeat": "all"}),
        ("crossfade", {"on": False}),
        ("sleep", {"minutes": 30}),
    ],
)
def test_an_offline_coordinator_is_503_named_and_an_unknown_room_404(
    client, ids, fake, route, body
):
    fake.offline.add(ids["Living Room"])
    r = client.post(f"/api/groups/{ids['Den']}/{route}", json=body)
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Living Room"})
    r = client.post(f"/api/groups/RINCON_NOPE/{route}", json=body)
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})


def test_play_modes_are_not_counted_as_changes_to_the_groups_music(client, ids):
    living = ids["Living Room"]
    client.post(f"/api/groups/{living}/playmode", json={"shuffle": True, "repeat": "all"})
    client.post(f"/api/groups/{living}/crossfade", json={"on": True})
    client.post(f"/api/groups/{living}/sleep", json={"minutes": 15})
    assert client.app.state.group_requests.keys() == set()  # Liked Songs queueing goes on


def test_a_play_mode_from_another_page_must_come_from_the_hub(client, ids, fake):
    r = client.post(
        f"/api/groups/{ids['Patio']}/sleep",
        json={"minutes": 15},
        headers={"Origin": "http://evil.example"},
    )
    assert r.status_code == 403 and fake.calls == []
