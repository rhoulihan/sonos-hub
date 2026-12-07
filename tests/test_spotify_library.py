import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest

from sonos_hub.model import SpotifyItem
from sonos_hub.spotify_auth import TOKEN_URL, SpotifyAuth
from sonos_hub.spotify_errors import (
    SpotifyBusy,
    SpotifyError,
    SpotifyForbidden,
    SpotifyLikedEmpty,
    SpotifyLoginError,
    SpotifyNotConfigured,
    SpotifyNotConnected,
)
from sonos_hub.spotify_library import API_URL, SpotifyLibrary
from sonos_hub.store import SpotifyAuthRow

FIXTURES = Path(__file__).parent / "fixtures" / "spotify"  # recorded shapes, placeholder content

MIX = "spotify:playlist:examplemix000000000001"
ALBUM = "spotify:album:examplealbum0000000001"
MIX_ART = "https://mosaic.example.com/640/example-mix-mosaic.jpg"
ALBUM_ART = "https://images.example.com/example-album-640.jpg"
OTHER_ART = "https://images.example.com/another-album-640.jpg"


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def _track_uri(n: int) -> str:
    return f"spotify:track:demotrack{n:013d}"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


Answer = dict | httpx.Response | Callable[[httpx.Request], httpx.Response]


class FakeApi:
    """Spotify's Web API and token service behind an httpx.MockTransport.

    A GET carrying the access token last issued is answered from `answers` (a path under /v1 to
    a JSON body, a response, or a function of the request), and with 404 for any other path.
    `ahead` holds answers given first, in turn, to whatever GET comes. A refresh issues the next
    access token; with `accepting` False every access token is refused (401).
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []  # the GETs, not the token requests
        self.refreshes = 0
        self.issued = 1
        self.accepting = True
        self.answers: dict[str, Answer] = {
            "/me/player/recently-played": _fixture("recently_played"),
            "/playlists/examplemix000000000001": _fixture("playlist"),
            "/albums/examplealbum0000000001": _fixture("album"),
            "/me/playlists": _fixture("my_playlists"),
            "/me/albums": _fixture("saved_albums"),
            "/me/tracks": _fixture("saved_tracks"),
            "/search": _fixture("search"),
        }
        self.ahead: list[Answer] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url == TOKEN_URL:
            self.refreshes += 1
            self.issued += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"access-secret-{self.issued}",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                },
            )
        self.requests.append(request)
        if self.ahead:
            return _reply(self.ahead.pop(0), request)
        token = request.headers.get("Authorization")
        if not self.accepting or token != f"Bearer access-secret-{self.issued}":
            return _status(401, "The access token expired")
        answer = self.answers.get(request.url.path.removeprefix("/v1"))
        if answer is None:
            return _status(404, "Resource not found")
        return _reply(answer, request)

    def paths(self) -> list[str]:
        return [r.url.path.removeprefix("/v1") for r in self.requests]


def _reply(answer: Answer, request: httpx.Request) -> httpx.Response:
    if isinstance(answer, httpx.Response):
        return answer
    if callable(answer):
        return answer(request)
    return httpx.Response(200, json=answer)


def _status(status: int, message: str = "Placeholder", **headers: str) -> httpx.Response:
    return httpx.Response(
        status, json={"error": {"status": status, "message": message}}, headers=headers
    )


def _paged(body: dict, pages: int = 2) -> Callable[[httpx.Request], httpx.Response]:
    """`body` (a page of a library list) answered at every offset; the last at 50 * (pages-1)."""

    def answer(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        last = offset >= 50 * (pages - 1)
        nxt = f"{API_URL}{request.url.path[3:]}?offset={offset + 50}&limit=50"
        return httpx.Response(
            200,
            json=body | {"offset": offset, "next": None if last else nxt, "total": 50 * pages},
        )

    return answer


def _liked(total: int) -> Callable[[httpx.Request], httpx.Response]:
    """/me/tracks for a library of `total` liked songs, numbered from 1, newest first."""
    saved = _fixture("saved_tracks")
    template = saved["items"][0]

    def answer(request: httpx.Request) -> httpx.Response:
        offset, limit = int(request.url.params["offset"]), int(request.url.params["limit"])
        numbers = range(offset + 1, min(offset + limit, total) + 1)
        items = [
            template | {"track": template["track"] | {"uri": _track_uri(n), "name": f"Song {n}"}}
            for n in numbers
        ]
        nxt = f"{API_URL}/me/tracks?offset={offset + limit}&limit={limit}"
        more = offset + limit < total
        page = {"items": items, "limit": limit, "offset": offset, "total": total}
        return httpx.Response(200, json=saved | page | {"next": nxt if more else None})

    return answer


@pytest.fixture
def api():
    return FakeApi()


@pytest.fixture
def http(api):
    with httpx.Client(transport=httpx.MockTransport(api.handler)) as client:
        yield client


@pytest.fixture
def auth(store, http):
    """Signed in, with an access token good for the next hour."""
    now = time.time()
    store.save_spotify_auth(
        SpotifyAuthRow("refresh-secret-1", "access-secret-1", now + 3600, now, "Demo User")
    )
    return SpotifyAuth(store, "example-client-id", http)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def library(auth, http, clock, sleeps):
    return SpotifyLibrary(auth, http, clock=clock, sleep=sleeps.append)


def _uris(items: list[SpotifyItem]) -> list[str]:
    return [i.uri for i in items]


# -- the item ------------------------------------------------------------------------------------


def test_a_spotify_item_is_plain_json():
    item = SpotifyItem(MIX, "playlist", "Example Mix", "Demo User", MIX_ART)
    assert item.to_dict() == {
        "uri": MIX,
        "kind": "playlist",
        "title": "Example Mix",
        "subtitle": "Demo User",
        "art_url": MIX_ART,
    }


# -- recently played -----------------------------------------------------------------------------


def test_recent_lists_each_context_once_newest_first_then_tracks_without_one(library, api):
    assert library.recent() == [
        SpotifyItem(MIX, "playlist", "Example Mix", "Demo User", MIX_ART),
        SpotifyItem("liked", "liked", "Liked Songs", None, None),
        SpotifyItem(ALBUM, "album", "Example Album", "Demo Artist", ALBUM_ART),
        SpotifyItem(
            _track_uri(4), "track", "Example Song Four", "Demo Artist, Example Guest", OTHER_ART
        ),
        SpotifyItem(_track_uri(8), "track", "Example Song Eight", "Example Guest", OTHER_ART),
    ]
    # The artist context is left out: the speakers can't play an artist by its URI.
    (played,) = [r for r in api.requests if r.url.path == "/v1/me/player/recently-played"]
    assert played.url.params["limit"] == "50"


def test_recent_reads_names_and_art_without_reading_playlist_contents(library, api):
    library.recent()
    assert sorted(api.paths()) == [
        "/albums/examplealbum0000000001",
        "/me/player/recently-played",
        "/playlists/examplemix000000000001",
        "/playlists/privatemix000000000002",
    ]
    for request in api.requests:
        if request.url.path.startswith("/v1/playlists/"):
            assert request.url.params["fields"] == "name,images,owner(display_name)"


@pytest.mark.parametrize("status", [403, 404])
def test_a_context_spotify_wont_describe_is_left_out(library, api, status):
    # Private, deleted, or not for an app in Development Mode.
    api.answers["/playlists/examplemix000000000001"] = _status(status)
    assert MIX not in _uris(library.recent())
    assert ALBUM in _uris(library.recent())


def test_recent_keeps_names_and_art_for_an_hour(library, api, clock):
    first = library.recent()
    api.requests.clear()
    clock.now += 3599
    assert library.recent() == first
    assert api.paths() == ["/me/player/recently-played"]  # the 404 is remembered too
    api.requests.clear()
    clock.now += 1
    library.recent()
    assert len(api.requests) == 4  # read again after an hour


def test_recent_knows_a_playlist_by_its_older_uri_too(library, api):
    body = _fixture("recently_played")
    body["items"][1]["context"]["uri"] = "spotify:user:demo-user:playlist:examplemix000000000001"
    api.answers["/me/player/recently-played"] = body
    assert _uris(library.recent()).count(MIX) == 1
    assert api.paths().count("/playlists/examplemix000000000001") == 1


def test_recent_with_nothing_played(library, api):
    api.answers["/me/player/recently-played"] = _fixture("recently_played") | {"items": []}
    assert library.recent() == []


@pytest.mark.parametrize(
    ("images", "expected"),
    [
        pytest.param(
            [(60, "60"), (1000, "1000"), (640, "640"), (300, "300")], "640", id="largest-to-640"
        ),
        pytest.param([(300, "300"), (60, "60")], "300", id="all-smaller"),
        pytest.param([(1200, "1200"), (800, "800")], "800", id="all-larger"),
        pytest.param([(None, "cover"), (60, "60")], "60", id="sized-first"),
        pytest.param([(None, "cover")], "cover", id="unknown-size"),
        pytest.param([], None, id="none"),
    ],
)
def test_playlist_art_is_the_largest_image_at_most_640_px(library, api, images, expected):
    body = _fixture("playlist")
    body["images"] = [
        {"height": size, "url": f"https://images.example.com/{name}.jpg", "width": size}
        for size, name in images
    ]
    api.answers["/playlists/examplemix000000000001"] = body
    (mix,) = [i for i in library.recent() if i.uri == MIX]
    assert mix.art_url == (expected and f"https://images.example.com/{expected}.jpg")


def test_playlist_without_images(library, api):
    api.answers["/playlists/examplemix000000000001"] = _fixture("playlist") | {"images": None}
    (mix,) = [i for i in library.recent() if i.uri == MIX]
    assert mix.art_url is None


# -- the library, by pages -----------------------------------------------------------------------


def test_playlists(library, api):
    assert library.playlists() == {
        "items": [
            SpotifyItem(MIX, "playlist", "Example Mix", "Demo User", MIX_ART),
            SpotifyItem(
                "spotify:playlist:roadtripmix00000000003",
                "playlist",
                "Road Trip Example",
                "Another Listener",
                "https://images.example.com/road-trip-cover.jpg",
            ),
            SpotifyItem(
                "spotify:playlist:emptymix00000000000004",
                "playlist",
                "Empty Example",
                "Demo User",
                None,
            ),
        ],
        "next_offset": None,
    }
    (request,) = api.requests
    assert request.url.path == "/v1/me/playlists"
    assert dict(request.url.params) == {"limit": "50", "offset": "0"}


def test_albums(library):
    assert library.albums() == {
        "items": [
            SpotifyItem(ALBUM, "album", "Example Album", "Demo Artist", ALBUM_ART),
            SpotifyItem(
                "spotify:album:examplealbum0000000002",
                "album",
                "Another Example Album",
                "Example Guest",
                OTHER_ART,
            ),
        ],
        "next_offset": None,
    }


def test_liked_leaves_out_local_files(library):
    # A local file has no Spotify URI to play: spotify:local:… is the owner's own copy.
    assert library.liked() == {
        "items": [
            SpotifyItem(_track_uri(1), "track", "Example Song One", "Demo Artist", ALBUM_ART),
            SpotifyItem(
                _track_uri(4), "track", "Example Song Four", "Demo Artist, Example Guest", OTHER_ART
            ),
        ],
        "next_offset": None,
    }


@pytest.mark.parametrize(
    ("method", "path", "fixture"),
    [
        ("playlists", "/me/playlists", "my_playlists"),
        ("albums", "/me/albums", "saved_albums"),
        ("liked", "/me/tracks", "saved_tracks"),
    ],
)
def test_pages_give_the_offset_of_the_next(library, api, method, path, fixture):
    api.answers[path] = _paged(_fixture(fixture), pages=3)
    read = getattr(library, method)
    assert read()["next_offset"] == 50
    assert read(offset=50)["next_offset"] == 100
    assert read(offset=100)["next_offset"] is None  # the last page
    assert [r.url.params["offset"] for r in api.requests] == ["0", "50", "100"]
    assert {r.url.params["limit"] for r in api.requests} == {"50"}


def test_a_library_list_skips_entries_it_cant_play(library, api):
    body = _fixture("my_playlists")
    body["items"] = [None, {"name": "No URI"}, *body["items"][:1], {"uri": MIX}]
    api.answers["/me/playlists"] = body
    assert _uris(library.playlists()["items"]) == [MIX]


# -- Liked Songs, to play ------------------------------------------------------------------------


def test_liked_uris_are_the_newest_100_in_two_pages_of_50(library, api):
    api.answers["/me/tracks"] = _liked(130)
    assert library.liked_uris() == [_track_uri(n) for n in range(1, 101)]
    assert [(r.url.params["offset"], r.url.params["limit"]) for r in api.requests] == [
        ("0", "50"),
        ("50", "50"),
    ]


def test_liked_uris_of_a_smaller_library(library, api):
    api.answers["/me/tracks"] = _liked(30)
    assert library.liked_uris() == [_track_uri(n) for n in range(1, 31)]
    assert len(api.requests) == 1


def test_liked_uris_with_a_smaller_cap(library, api):
    api.answers["/me/tracks"] = _liked(130)
    assert library.liked_uris(max=60) == [_track_uri(n) for n in range(1, 61)]
    assert [(r.url.params["offset"], r.url.params["limit"]) for r in api.requests] == [
        ("0", "50"),
        ("50", "10"),
    ]


def test_liked_uris_leave_out_local_files(library):
    assert library.liked_uris() == [_track_uri(1), _track_uri(4)]


def test_liked_uris_leave_out_songs_that_cant_play_in_the_owners_country(library, api):
    saved = _fixture("saved_tracks")
    saved["items"][0]["track"]["is_playable"] = False
    saved["items"][2]["track"]["is_playable"] = True
    api.answers["/me/tracks"] = saved
    assert library.liked_uris() == [_track_uri(4)]
    (request,) = api.requests
    assert request.url.params["market"] == "from_token"  # what makes Spotify say is_playable


# -- search --------------------------------------------------------------------------------------


def test_search_asks_for_ten_of_each_kind(library, api):
    found = library.search("example mix")
    (request,) = api.requests
    assert request.url.path == "/v1/search"
    assert dict(request.url.params) == {
        "q": "example mix",
        "type": "track,album,playlist",
        "limit": "10",
    }
    assert found == {
        "tracks": [
            SpotifyItem(_track_uri(2), "track", "Example Song Two", "Demo Artist", ALBUM_ART),
            SpotifyItem(_track_uri(7), "track", "Example Song Seven", "Example Guest", OTHER_ART),
        ],
        "albums": [
            SpotifyItem(ALBUM, "album", "Example Album", "Demo Artist", ALBUM_ART),
            SpotifyItem(
                "spotify:album:examplealbum0000000002",
                "album",
                "Another Example Album",
                "Example Guest",
                OTHER_ART,
            ),
        ],
        "playlists": [  # the null Spotify sends for a playlist it won't show is left out
            SpotifyItem(MIX, "playlist", "Example Mix", "Demo User", MIX_ART),
            SpotifyItem(
                "spotify:playlist:examplemix000000000005",
                "playlist",
                "Example Mix Two",
                "Another Listener",
                "https://images.example.com/example-mix-two-640.jpg",
            ),
        ],
    }


def test_search_with_a_kind_missing_from_the_reply(library, api):
    api.answers["/search"] = {"tracks": _fixture("search")["tracks"]}
    found = library.search("example")
    assert len(found["tracks"]) == 2
    assert found["albums"] == found["playlists"] == []


# -- errors --------------------------------------------------------------------------------------


def test_every_request_carries_the_access_token(library, api):
    library.recent()
    assert {r.headers["Authorization"] for r in api.requests} == {"Bearer access-secret-1"}


def test_a_refused_access_token_is_refreshed_and_the_request_sent_again(library, api, store):
    api.ahead = [_status(401, "The access token expired")]
    assert len(library.playlists()["items"]) == 3
    assert api.refreshes == 1
    assert [r.headers["Authorization"] for r in api.requests] == [
        "Bearer access-secret-1",
        "Bearer access-secret-2",
    ]
    assert store.spotify_auth().access_token == "access-secret-2"
    library.albums()
    assert api.refreshes == 1  # the new token is kept


def test_a_refreshed_token_refused_too_is_not_connected(library, api):
    api.accepting = False
    with pytest.raises(SpotifyNotConnected):
        library.playlists()
    assert api.refreshes == 1
    assert len(api.requests) == 2


def test_a_refused_refresh_is_not_connected(auth, api, store):
    api.ahead = [_status(401)]

    def refused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    transport = httpx.MockTransport(lambda r: refused(r) if r.url == TOKEN_URL else api.handler(r))
    with httpx.Client(transport=transport) as http:
        library = SpotifyLibrary(SpotifyAuth(store, "example-client-id", http), http)
        with pytest.raises(SpotifyNotConnected):
            library.playlists()
    assert store.spotify_auth() is None  # signed out: Settings offers to connect again


def test_not_signed_in(library, api, store):
    store.clear_spotify_auth()
    with pytest.raises(SpotifyNotConnected):
        library.recent()
    assert api.requests == []


def test_a_rate_limit_is_waited_out_once(library, api, sleeps):
    api.ahead = [_status(429, "API rate limit exceeded", **{"Retry-After": "3"})]
    assert len(library.playlists()["items"]) == 3
    assert sleeps == [3.0]
    assert len(api.requests) == 2


def test_a_rate_limit_that_lasts_is_busy(library, api, sleeps):
    api.ahead = [_status(429, **{"Retry-After": "1"}), _status(429, **{"Retry-After": "1"})]
    with pytest.raises(SpotifyBusy):
        library.playlists()
    assert sleeps == [1.0]
    assert len(api.requests) == 2


@pytest.mark.parametrize("retry_after", ["6", "3600", "soon", None])
def test_a_rate_limit_longer_than_5_s_or_unstated_is_busy_at_once(
    library, api, sleeps, retry_after
):
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    api.ahead = [_status(429, **headers)]
    with pytest.raises(SpotifyBusy):
        library.playlists()
    assert sleeps == []
    assert len(api.requests) == 1


def test_a_rate_limit_of_5_s_is_waited(library, api, sleeps):
    api.ahead = [_status(429, **{"Retry-After": "5"})]
    library.playlists()
    assert sleeps == [5.0]


def test_a_rate_limit_on_a_context_lookup_is_waited_out(library, api, sleeps):
    api.answers["/playlists/examplemix000000000001"] = _once(
        _status(429, **{"Retry-After": "2"}), _fixture("playlist")
    )
    assert MIX in _uris(library.recent())
    assert sleeps == [2.0]


def _once(first: httpx.Response, then: dict) -> Callable[[httpx.Request], httpx.Response]:
    answers = [first]
    return lambda request: answers.pop() if answers else httpx.Response(200, json=then)


@pytest.mark.parametrize("status", [500, 502, 503])
def test_a_spotify_failure_is_busy(library, api, status):
    api.ahead = [_status(status)]
    with pytest.raises(SpotifyBusy):
        library.search("example")
    assert len(api.requests) == 1  # not tried again


def test_a_failed_context_lookup_is_busy(library, api):
    api.answers["/albums/examplealbum0000000001"] = _status(503)
    with pytest.raises(SpotifyBusy):
        library.recent()


def test_spotify_unreachable_is_busy(library, api):
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    api.ahead = [unreachable]
    with pytest.raises(SpotifyBusy):
        library.playlists()


@pytest.mark.parametrize(
    "call",
    [
        lambda library: library.recent(),
        lambda library: library.playlists(),
        lambda library: library.albums(),
        lambda library: library.liked(),
        lambda library: library.liked_uris(),
        lambda library: library.search("example"),
    ],
    ids=["recent", "playlists", "albums", "liked", "liked_uris", "search"],
)
def test_spotify_refusing_the_hub_is_forbidden(library, api, call):
    # The app owner's Premium has lapsed, the account isn't on the app's user list, or
    # Development Mode doesn't allow the call: connecting again won't help.
    api.ahead = [_status(403, "Check settings on developer.spotify.com/dashboard")]
    with pytest.raises(SpotifyForbidden):
        call(library)
    assert len(api.requests) == 1


@pytest.mark.parametrize(
    "reply",
    [
        _status(400, "Bad request"),
        _status(404, "Resource not found"),
        httpx.Response(200, text="<html>Example error page</html>"),
        httpx.Response(200, json=["not", "an", "object"]),
    ],
    ids=["400", "404", "not-json", "not-an-object"],
)
def test_an_unexpected_reply_is_a_spotify_error_not_busy(library, api, reply):
    api.ahead = [reply]
    with pytest.raises(SpotifyError) as exc:
        library.playlists()
    assert type(exc.value) is SpotifyError  # not SpotifyBusy: trying later won't help
    assert len(api.requests) == 1


@pytest.mark.parametrize(
    "reply",
    [_status(400, "Invalid base62 id"), httpx.Response(200, text="<html>Example error</html>")],
    ids=["400", "not-json"],
)
def test_a_context_spotify_answers_oddly_about_is_left_out(library, api, reply):
    # One list Spotify won't describe sensibly doesn't cost the owner the rest of Recent.
    api.answers["/albums/examplealbum0000000001"] = reply
    assert _uris(library.recent())[:2] == [MIX, "liked"]
    assert ALBUM not in _uris(library.recent())


@pytest.mark.parametrize(
    ("path", "reply", "logged"),
    [
        (
            "/albums/examplealbum0000000001",
            _status(503),
            "Spotify answered 503 for /albums/{id}",
        ),
        (
            "/playlists/examplemix000000000001",
            _status(400, "Invalid base62 id"),
            "Spotify answered 400 for /playlists/{id}",
        ),
        (
            "/playlists/examplemix000000000001",
            httpx.Response(200, text="<html>Example error</html>"),
            "Spotify's reply for /playlists/{id} couldn't be read",
        ),
    ],
    ids=["busy", "odd", "unreadable"],
)
def test_a_context_lookup_is_logged_by_its_path_not_its_id(
    library, api, caplog, path, reply, logged
):
    # A playlist's id is private: the log names the kind of lookup only.
    api.answers[path] = reply
    with caplog.at_level(logging.INFO, logger="sonos_hub.spotify_library"):
        try:
            library.recent()
        except SpotifyBusy:
            pass
    assert logged in caplog.text
    assert path.rsplit("/", 1)[1] not in caplog.text


def test_a_context_answered_oddly_is_asked_about_again_next_time(library, api):
    # Unlike a 403 or 404, an odd reply may not last: it isn't remembered.
    api.answers["/albums/examplealbum0000000001"] = _status(400, "Placeholder")
    assert ALBUM not in _uris(library.recent())
    api.answers["/albums/examplealbum0000000001"] = _fixture("album")
    assert ALBUM in _uris(library.recent())


def test_a_context_lookup_refused_after_a_refresh_is_not_connected(library, api):
    api.answers["/albums/examplealbum0000000001"] = _status(401)
    with pytest.raises(SpotifyNotConnected):
        library.recent()


def test_a_context_lookup_in_flight_holds_up_no_other_call(library, api):
    # The cache of names and art is locked only to read or change it, never while Spotify answers.
    started, release = threading.Event(), threading.Event()
    lookups: list[httpx.Request] = []

    def album(request: httpx.Request) -> httpx.Response:
        lookups.append(request)
        if len(lookups) == 1:
            started.set()
            assert release.wait(5)
        return httpx.Response(200, json=_fixture("album"))

    api.answers["/albums/examplealbum0000000001"] = album
    with ThreadPoolExecutor(2) as pool:
        try:
            first = pool.submit(library.recent)
            assert started.wait(5)
            assert ALBUM in _uris(pool.submit(library.recent).result(timeout=5))
        finally:
            release.set()
        assert ALBUM in _uris(first.result(timeout=5))


@pytest.mark.parametrize(
    "error",
    [
        SpotifyNotConfigured,
        SpotifyNotConnected,
        SpotifyLoginError,
        SpotifyBusy,
        SpotifyForbidden,
        SpotifyLikedEmpty,
    ],
)
def test_every_spotify_error_is_a_spotify_error(error):
    assert issubclass(error, SpotifyError)


# -- secrets -------------------------------------------------------------------------------------


def test_no_access_token_is_ever_logged_or_in_an_error(library, api, caplog):
    caplog.set_level(logging.DEBUG)
    errors: list[BaseException] = []

    def failing(call: Callable[[], object]) -> None:
        with pytest.raises(Exception) as exc:  # each kind is tested above
            call()
        errors.append(exc.value)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Temporary failure in name resolution", request=request)

    api.ahead = [_status(401)]
    library.recent()  # refreshes
    api.ahead = [_status(429, **{"Retry-After": "1"}), _status(429, **{"Retry-After": "1"})]
    failing(library.playlists)
    api.ahead = [_status(503)]
    failing(library.albums)
    api.ahead = [unreachable]
    failing(library.liked)
    api.ahead = [_status(403)]
    failing(library.liked)
    api.ahead = [_status(400)]
    failing(library.liked)
    api.accepting = False
    failing(lambda: library.search("example"))

    assert "HTTP Request" in caplog.text  # httpx's own lines were captured too
    assert api.refreshes == 2
    for secret in ("access-secret", "refresh-secret"):
        assert secret not in caplog.text
        for error in errors:
            for told in (error, error.__cause__):
                assert secret not in str(told) and secret not in repr(told)
    assert any(error.__cause__ is not None for error in errors)
    assert {type(error) for error in errors} == {
        SpotifyBusy,
        SpotifyForbidden,
        SpotifyError,
        SpotifyNotConnected,
    }
