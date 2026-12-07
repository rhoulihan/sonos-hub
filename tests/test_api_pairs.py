"""POST /api/pairs and DELETE /api/pairs/{uuid}: two rooms made one stereo pair, and one pair made
two rooms again, on the speakers themselves."""

import pytest


@pytest.fixture
def apart(fake):
    """The fake home with every room on its own: Living Room and Den (two Play:3s) can pair."""
    for name in ("Den", "Kitchen"):
        fake.unjoin(next(u for u, r in fake.snapshot().rooms.items() if r.name == name))
    fake.calls.clear()


def _pair(client, left: str, right: str):
    return client.post("/api/pairs", json={"left": left, "right": right})


def test_pair_204_and_the_state_has_one_room_without_waiting_for_an_event(
    apart, deaf_client, ids, fake
):
    living, den = ids["Living Room"], ids["Den"]
    r = _pair(deaf_client, living, den)
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [("create_stereo_pair", living, den)]
    rooms = deaf_client.get("/api/state").json()["rooms"]
    assert den not in rooms
    assert rooms[living]["name"] == "Living Room"
    assert (rooms[living]["member_uuids"], rooms[living]["stereo_pair"]) == ([living, den], True)


def test_separate_204_and_the_state_has_both_rooms_again(apart, deaf_client, ids, fake):
    living, den = ids["Living Room"], ids["Den"]
    assert _pair(deaf_client, living, den).status_code == 204
    r = deaf_client.delete(f"/api/pairs/{living}")
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls[-1] == ("separate_stereo_pair", living)
    rooms = deaf_client.get("/api/state").json()["rooms"]
    assert (rooms[living]["name"], rooms[den]["name"]) == ("Living Room", "Den")
    assert not rooms[living]["stereo_pair"] and rooms[den]["member_uuids"] == [den]


def test_every_room_in_the_state_says_whether_it_is_a_stereo_pair(client):
    rooms = client.get("/api/state").json()["rooms"]
    assert [room["stereo_pair"] for room in rooms.values()] == [False] * 4


@pytest.mark.parametrize(
    ("setup", "left", "right", "reason"),
    [
        (
            lambda fake, ids: None,
            "Living Room",
            "Kitchen",
            "Living Room is a Play:3 and Kitchen a Play:5: only speakers of the same model pair",
        ),
        (lambda fake, ids: fake.offline.add(ids["Den"]), "Living Room", "Den", "Den is offline"),
        (
            lambda fake, ids: fake.join(ids["Living Room"], ids["Patio"]),
            "Living Room",
            "Den",
            "Living Room is grouped with other rooms: ungroup it first",
        ),
        (
            lambda fake, ids: fake.create_stereo_pair(ids["Living Room"], ids["Den"]),
            "Kitchen",
            "Living Room",
            "Living Room already has more than one speaker",
        ),
    ],
    ids=["models", "offline", "grouped", "paired"],
)
def test_rooms_that_cannot_pair_are_409_with_the_reason(
    apart, fake, ids, client, setup, left, right, reason
):
    setup(fake, ids)
    fake.calls.clear()
    r = _pair(client, ids[left], ids[right])
    assert (r.status_code, r.json()) == (409, {"error": "cannot_pair", "reason": reason})
    assert fake.calls == []


def test_separating_a_room_that_is_no_stereo_pair_is_409_with_the_reason(client, ids, fake):
    r = client.delete(f"/api/pairs/{ids['Patio']}")
    reason = "Patio isn't a stereo pair"
    assert (r.status_code, r.json()) == (409, {"error": "cannot_pair", "reason": reason})
    assert fake.calls == []


@pytest.mark.parametrize(
    "body",
    [
        {"left": "{Living Room}", "right": "{Living Room}"},  # a room can't pair with itself
        {"left": "{Living Room}"},
        {"right": "{Den}"},
        {"left": "{Living Room}", "right": None},
        {"left": "{Living Room}", "right": 5},
        {"left": "{Living Room}", "right": "{Den}", "sub": "{Kitchen}"},
        {},
    ],
)
def test_an_invalid_body_is_422_and_nothing_is_sent(apart, client, ids, fake, body):
    def fill(value: object) -> object:
        return ids[value.strip("{}")] if isinstance(value, str) else value

    r = client.post("/api/pairs", json={key: fill(value) for key, value in body.items()})
    assert r.status_code == 422
    assert fake.calls == []
    assert client.app.state.group_requests.keys() == set()


@pytest.mark.parametrize(
    "request_",
    [
        lambda c, ids: _pair(c, "RINCON_NOPE", ids["Den"]),
        lambda c, ids: _pair(c, ids["Living Room"], "RINCON_NOPE"),
        lambda c, ids: c.delete("/api/pairs/RINCON_NOPE"),
    ],
    ids=["left", "right", "separate"],
)
def test_an_unknown_room_is_404_and_keeps_no_count(apart, client, ids, fake, request_):
    r = request_(client, ids)
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})
    assert fake.calls == []
    assert client.app.state.group_requests.keys() == set()


def test_separating_an_offline_pair_is_503_naming_it(apart, client, ids, fake):
    living, den = ids["Living Room"], ids["Den"]
    assert _pair(client, living, den).status_code == 204
    fake.offline.add(living)
    r = client.delete(f"/api/pairs/{living}")
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Living Room"})


def test_pairing_and_separating_are_counted_for_each_group_they_change(apart, client, ids):
    living, den = ids["Living Room"], ids["Den"]
    requests = client.app.state.group_requests
    assert _pair(client, living, den).status_code == 204
    assert (requests.count(living), requests.count(den)) == (1, 1)
    assert client.delete(f"/api/pairs/{living}").status_code == 204
    assert (requests.count(living), requests.count(den)) == (2, 1)


@pytest.mark.parametrize(
    "request_",
    [
        lambda c, ids, headers: c.post(
            "/api/pairs", json={"left": ids["Living Room"], "right": ids["Den"]}, headers=headers
        ),
        lambda c, ids, headers: c.delete(f"/api/pairs/{ids['Living Room']}", headers=headers),
    ],
    ids=["pair", "separate"],
)
def test_a_pairing_from_another_page_must_come_from_the_hub(apart, client, ids, fake, request_):
    r = request_(client, ids, {"Origin": "http://evil.example"})
    assert r.status_code == 403 and fake.calls == []
