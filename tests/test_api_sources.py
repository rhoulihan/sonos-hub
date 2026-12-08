"""Favorites, radio stations and the queue over REST, against the FakeGateway."""

import pytest

from sonos_hub.model import QueueItem

STATION = {"name": "Example FM", "url": "http://example.com/stream"}


def _seed(fake, coord, titles="ABC"):
    """Give the group led by `coord` a queue with one entry per letter of `titles`."""
    fake.queues[coord] = [QueueItem(i, t, None, None) for i, t in enumerate(titles)]


def _titles(client, uuid):
    r = client.get(f"/api/groups/{uuid}/queue")
    assert r.status_code == 200
    return [item["title"] for item in r.json()]


def _group(client, coord):
    return next(
        g for g in client.get("/api/state").json()["groups"] if g["coordinator_uuid"] == coord
    )


# -- the brief's tests -------------------------------------------------------------------------


def test_play_station_uses_radio(client, ids, fake, store):
    st = client.post(
        "/api/stations", json={"name": "Example FM", "url": "http://example.com/stream"}
    ).json()
    client.post(f"/api/groups/{ids['Patio']}/station", json={"id": st["id"]})
    assert fake.calls[-1] == (
        "play_uri",
        ids["Patio"],
        "http://example.com/stream",
        "Example FM",
        True,
    )


def test_station_bad_url_422(client):
    assert client.post("/api/stations", json={"name": "x", "url": "ftp://x"}).status_code == 422


def test_queue_move(client, ids, fake):
    patio = ids["Patio"]
    _seed(fake, patio)
    r = client.post(f"/api/groups/{patio}/queue/move", json={"index": 0, "new_index": 2})
    assert (r.status_code, r.content) == (204, b"")
    assert _titles(client, patio) == ["B", "C", "A"]


def test_favorites_list(client):
    assert len(client.get("/api/favorites").json()) == 2


# -- favorites ---------------------------------------------------------------------------------


def test_favorites_are_the_gateways(client, fake):
    assert client.get("/api/favorites").json() == [f.to_dict() for f in fake.favorites()]


def test_play_favorite(client, ids, fake):
    patio = ids["Patio"]
    r = client.post(f"/api/groups/{patio}/favorite", json={"id": "FV:2/2"})
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [("play_favorite", patio, "FV:2/2")]
    group = _group(client, patio)
    assert (group["transport"], group["track"]["title"]) == ("PLAYING", "Example Radio")


def test_unknown_favorite_404(client, ids, fake):
    r = client.post(f"/api/groups/{ids['Patio']}/favorite", json={"id": "FV:2/99"})
    assert (r.status_code, r.json()) == (404, {"error": "unknown_item"})
    assert fake.calls == []


# -- stations ----------------------------------------------------------------------------------


def test_station_crud(client):
    logo = "http://example.com/logo.png"
    created = client.post("/api/stations", json={**STATION, "logo_url": logo})
    assert created.status_code == 201
    station = created.json()
    assert station == {"id": station["id"], **STATION, "logo_url": logo}
    assert client.get("/api/stations").json() == [station]

    path = f"/api/stations/{station['id']}"
    renamed = client.put(path, json={"name": "Example FM HD", "url": "https://example.com/hd"})
    assert renamed.status_code == 200
    assert renamed.json() == {
        "id": station["id"],
        "name": "Example FM HD",
        "url": "https://example.com/hd",
        "logo_url": None,
    }
    assert client.get("/api/stations").json() == [renamed.json()]

    deleted = client.delete(path)
    assert (deleted.status_code, deleted.content) == (204, b"")
    assert client.get("/api/stations").json() == []


def test_new_station_without_a_logo(client):
    assert client.post("/api/stations", json=STATION).json()["logo_url"] is None


@pytest.mark.parametrize(("method", "body"), [("PUT", STATION), ("DELETE", None)])
def test_missing_station_404(client, method, body):
    r = client.request(method, "/api/stations/99", json=body)
    assert (r.status_code, r.json()) == (404, {"error": "unknown_item"})


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "url": "ftp://x"},
        {"name": "x", "url": "example.com/stream"},  # no scheme
        {"name": "x", "url": "http://"},  # no host
        {"name": "x", "url": "javascript:alert(1)"},
        {"name": "x", "url": "file:///etc/passwd"},
        {"name": "", "url": "http://example.com/stream"},
        {"name": "x"},
        {"url": "http://example.com/stream"},
        {"name": 5, "url": "http://example.com/stream"},
        {"name": "x", "url": "http://example.com/stream", "logo_url": 5},
    ],
)
def test_invalid_station_422_and_nothing_stored(client, store, body):
    assert client.post("/api/stations", json=body).status_code == 422
    assert store.stations() == []


BAD_URLS = [
    " http://example.com/stream",
    "http://example.com/stream ",
    "http://example.com/my stream",
    "http://example.com/stream\n",
    "http://example.com/\tstream",
    "HTTP://example.com/stream",
    "http:///stream",  # no host
    "http://:8000/stream",  # a port, no host
    "https//example.com/stream",
    "//example.com/stream",
    "data:image/png;base64,AAAA",
]


@pytest.mark.parametrize("url", BAD_URLS)
@pytest.mark.parametrize("field", ["url", "logo_url"])
def test_station_urls_must_be_plain_http_or_https(client, store, field, url):
    body = {**STATION, "logo_url": "https://example.com/logo.png", field: url}
    assert client.post("/api/stations", json=body).status_code == 422
    assert store.stations() == []


@pytest.mark.parametrize(
    "url",
    ["http://example.com/stream", "https://example.com:8443/live.aac?id=1", "http://10.0.0.5/s"],
)
def test_station_urls_accepted_as_given(client, url):
    body = {"name": "x", "url": url, "logo_url": url}
    station = client.post("/api/stations", json=body).json()
    assert (station["url"], station["logo_url"]) == (url, url)


def test_station_logo_may_be_null(client):
    assert client.post("/api/stations", json={**STATION, "logo_url": None}).status_code == 201


def test_update_with_a_bad_url_422_and_the_station_is_unchanged(client, store):
    station = client.post("/api/stations", json=STATION).json()
    r = client.put(f"/api/stations/{station['id']}", json={"name": "x", "url": "ftp://x"})
    assert r.status_code == 422
    assert [s.to_dict() for s in store.stations()] == [station]


def test_play_unknown_station_404(client, ids, fake):
    r = client.post(f"/api/groups/{ids['Patio']}/station", json={"id": 99})
    assert (r.status_code, r.json()) == (404, {"error": "unknown_item"})
    assert fake.calls == []


def test_play_station_shows_its_name(client, ids):
    patio = ids["Patio"]
    station = client.post("/api/stations", json=STATION).json()
    r = client.post(f"/api/groups/{patio}/station", json={"id": station["id"]})
    assert (r.status_code, r.content) == (204, b"")
    group = _group(client, patio)
    assert (group["transport"], group["track"]["station"]) == ("PLAYING", "Example FM")


# -- queue -------------------------------------------------------------------------------------


def test_queue_items(client, ids, fake):
    patio = ids["Patio"]
    art = "http://192.168.1.24:1400/getaa?s=1&u=a"
    fake.queues[patio] = [QueueItem(0, "A", "Artist", art, 161), QueueItem(1, "B", None, None)]
    assert client.get(f"/api/groups/{patio}/queue").json() == [
        {"index": 0, "title": "A", "artist": "Artist", "art_url": art, "duration_s": 161},
        {"index": 1, "title": "B", "artist": None, "art_url": None, "duration_s": None},
    ]


def test_empty_queue(client, ids):
    assert client.get(f"/api/groups/{ids['Patio']}/queue").json() == []


def test_a_group_members_queue_is_its_coordinators(client, ids, fake):
    living, den = ids["Living Room"], ids["Den"]
    _seed(fake, living)
    assert _titles(client, den) == ["A", "B", "C"]
    assert client.delete(f"/api/groups/{den}/queue/1").status_code == 204
    assert _titles(client, living) == ["A", "C"]
    assert fake.calls == [("remove_from_queue", den, 1)]


def test_play_from_queue(client, ids, fake):
    patio = ids["Patio"]
    _seed(fake, patio)
    r = client.post(f"/api/groups/{patio}/queue/play", json={"index": 1})
    assert (r.status_code, r.content) == (204, b"")
    group = _group(client, patio)
    assert (group["transport"], group["track"]["title"]) == ("PLAYING", "B")


def test_clear_queue(client, ids, fake):
    patio = ids["Patio"]
    _seed(fake, patio)
    r = client.delete(f"/api/groups/{patio}/queue")
    assert (r.status_code, r.content) == (204, b"")
    assert _titles(client, patio) == []


PATIO = "{Patio}"  # filled in from the ids fixture


@pytest.mark.parametrize(
    ("method", "path", "body", "call"),
    [
        ("POST", "favorite", {"id": "FV:2/1"}, ("play_favorite", PATIO, "FV:2/1")),
        ("POST", "queue/play", {"index": 0}, ("play_from_queue", PATIO, 0)),
        ("DELETE", "queue/2", None, ("remove_from_queue", PATIO, 2)),
        ("POST", "queue/move", {"index": 2, "new_index": 0}, ("move_in_queue", PATIO, 2, 0)),
        ("POST", "queue/move", {"index": 1, "new_index": 1}, ("move_in_queue", PATIO, 1, 1)),
        ("DELETE", "queue", None, ("clear_queue", PATIO)),
    ],
)
def test_group_route_calls_the_gateway_and_returns_204(client, ids, fake, method, path, body, call):
    patio = ids["Patio"]
    _seed(fake, patio)
    r = client.request(method, f"/api/groups/{patio}/{path}", json=body)
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [tuple(patio if arg == PATIO else arg for arg in call)]


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "queue/play", {"index": 3}),
        ("DELETE", "queue/3", None),
        ("POST", "queue/move", {"index": 3, "new_index": 0}),
        ("POST", "queue/move", {"index": 0, "new_index": 3}),
    ],
)
def test_queue_index_out_of_range_404(client, ids, fake, method, path, body):
    patio = ids["Patio"]
    _seed(fake, patio)
    r = client.request(method, f"/api/groups/{patio}/{path}", json=body)
    assert (r.status_code, r.json()) == (404, {"error": "unknown_item"})
    assert _titles(client, patio) == ["A", "B", "C"]
    assert fake.calls == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "queue/play", {"index": -1}),
        ("POST", "queue/play", {"index": "1"}),  # JSON types only
        ("POST", "queue/play", {}),
        ("DELETE", "queue/-1", None),
        ("DELETE", "queue/x", None),
        ("POST", "queue/move", {"index": 0}),
        ("POST", "queue/move", {"index": 0, "new_index": -1}),
        ("POST", "favorite", {}),
        ("POST", "favorite", {"id": 2}),
        ("POST", "station", {"id": "1"}),
        ("POST", "station", {}),
    ],
)
def test_invalid_group_request_422_and_sends_nothing(client, ids, fake, method, path, body):
    patio = ids["Patio"]
    _seed(fake, patio)
    r = client.request(method, f"/api/groups/{patio}/{path}", json=body)
    assert r.status_code == 422
    assert fake.calls == []


def test_queue_of_an_unknown_room_404(client):
    r = client.get("/api/groups/NOPE/queue")
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})


def test_unreachable_coordinator_503_names_it_and_the_state_shows_it_offline(
    deaf_client, ids, fake
):
    living = ids["Living Room"]
    fake.offline.add(living)
    r = deaf_client.get(f"/api/groups/{ids['Den']}/queue")  # Den's group is led by Living Room
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Living Room"})
    # No event reports it: the read itself refreshed the state.
    assert deaf_client.get("/api/state").json()["rooms"][living]["online"] is False
