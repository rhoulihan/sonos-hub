"""Spotify over REST: sign-in, the library and search, playing on a group, the error codes, the
Host/Origin guard, and the FAKE hub's offline Spotify.

The real SpotifyAuth and SpotifyLibrary run here against Spotify behind an httpx.MockTransport:
no test calls Spotify.
"""

import base64
import hashlib
import json
import logging
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from sonos_hub import api as api_module
from sonos_hub.api import create_app
from sonos_hub.fake_spotify import FakeSpotifyAuth, FakeSpotifyLibrary
from sonos_hub.gateway import StillAdding
from sonos_hub.main import build_app
from sonos_hub.model import QueueItem, SpotifyItem
from sonos_hub.spotify_auth import AUTHORIZE_URL, ME_URL, TOKEN_URL, SpotifyAuth, SpotifySignIn
from sonos_hub.spotify_library import SpotifyLibrary, SpotifyReader

FIXTURES = Path(__file__).parent / "fixtures" / "spotify"  # recorded shapes, placeholder content
CLIENT_ID = "example-client-id"
CODE = "AQ-code-secret-placeholder-1"  # what Spotify's consent page sends the browser back with
MIX = "spotify:playlist:examplemix000000000001"
OTHER_MIX = "spotify:playlist:examplemix000000000005"  # in no list of Spotify's here
SONG_1, SONG_4 = "spotify:track:demotrack0000000000001", "spotify:track:demotrack0000000000004"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _status(status: int, **headers: str) -> httpx.Response:
    return httpx.Response(
        status, json={"error": {"status": status, "message": "Placeholder"}}, headers=headers
    )


class Spotify:
    """Spotify's token service, /v1/me and the library API behind an httpx.MockTransport.

    CODE is swapped for tokens when the verifier matches the last consent page's `challenge`;
    every token reply issues access-secret-N and refresh-secret-N. Library GETs are answered from
    `answers` (the recorded fixtures by path) with the access token last issued, and `ahead`
    holds replies given first, in turn, to whatever library GET comes. While `unreachable`, a
    library GET fails as a lost connection does.
    """

    def __init__(self) -> None:
        self.challenge: str | None = None
        self.issued = 0
        self.verifiers: list[str] = []
        self.requests: list[httpx.Request] = []  # the library GETs
        self.ahead: list[httpx.Response] = []
        self.unreachable = False
        self.answers: dict[str, dict | httpx.Response] = {
            "/me/player/recently-played": _fixture("recently_played"),
            "/playlists/examplemix000000000001": _fixture("playlist"),
            "/albums/examplealbum0000000001": _fixture("album"),
            "/me/playlists": _fixture("my_playlists"),
            "/me/albums": _fixture("saved_albums"),
            "/me/tracks": _fixture("saved_tracks"),
            "/search": _fixture("search"),
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url == TOKEN_URL:
            return self._token(dict(parse_qsl(request.content.decode())))
        if request.url != ME_URL:
            self.requests.append(request)
            if self.unreachable:
                raise httpx.ConnectError("Temporary failure in name resolution", request=request)
            if self.ahead:
                return self.ahead.pop(0)
        if request.headers.get("Authorization") != f"Bearer access-secret-{self.issued}":
            return _status(401)
        if request.url == ME_URL:
            return httpx.Response(200, json={"id": "demo-user", "display_name": "Demo User"})
        answer = self.answers.get(request.url.path.removeprefix("/v1"))
        if answer is None:
            return _status(404)
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    def _token(self, form: dict[str, str]) -> httpx.Response:
        if "code_verifier" in form:
            self.verifiers.append(form["code_verifier"])
        if form.get("grant_type") == "authorization_code":
            if form.get("code") != CODE or _challenge(form["code_verifier"]) != self.challenge:
                return httpx.Response(400, json={"error": "invalid_grant"})
        elif form.get("refresh_token") != f"refresh-secret-{self.issued}":
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.issued += 1
        return httpx.Response(
            200,
            json={
                "access_token": f"access-secret-{self.issued}",
                "refresh_token": f"refresh-secret-{self.issued}",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        )


def _query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


@pytest.fixture
def spotify():
    return Spotify()


@pytest.fixture
def api(settings, fake, store, discover, spotify, read_once):
    """A hub whose Spotify sign-in and library are the real ones, talking to `spotify`."""
    with httpx.Client(transport=httpx.MockTransport(spotify.handler)) as http:
        auth = SpotifyAuth(store, CLIENT_ID, http)
        library = SpotifyLibrary(auth, http, sleep=lambda seconds: None)
        app = create_app(
            fake,
            store,
            settings,
            discover_speakers=discover,
            spotify_auth=auth,
            spotify_library=library,
        )
        with TestClient(app) as c:
            yield read_once(c)


def _callback(api: TestClient, spotify: Spotify, code: str = CODE) -> str:
    """Begin a sign-in through the API; the address Spotify sends the browser back to."""
    r = api.post("/api/spotify/login")
    assert r.status_code == 200
    query = _query(r.json()["url"])
    spotify.challenge = query["code_challenge"]
    return f"http://127.0.0.1:8888/callback?code={code}&state={query['state']}"


@pytest.fixture
def signed_in(api, spotify):
    r = api.post("/api/spotify/complete", json={"pasted": _callback(api, spotify)})
    assert r.status_code == 200
    spotify.requests.clear()
    return api


def _eventually(check: Callable[[], bool], timeout: float = 2) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.005)


# -- signing in ------------------------------------------------------------------------------------


def test_status_before_signing_in(api):
    r = api.get("/api/spotify/status")
    assert r.status_code == 200
    assert r.json() == {
        "configured": True,
        "connected": False,
        "display_name": None,
        "expires_on": None,
    }


def test_login_gives_spotifys_consent_page(api, spotify, store):
    r = api.post("/api/spotify/login")
    assert r.status_code == 200 and list(r.json()) == ["url"]
    url = r.json()["url"]
    assert url.startswith(AUTHORIZE_URL + "?")
    assert _query(url)["client_id"] == CLIENT_ID
    assert store.pending_states() == [_query(url)["state"]]
    assert spotify.requests == [] and spotify.issued == 0  # nothing sent to Spotify yet


def test_complete_signs_in_and_status_shows_who_and_until_when(api, spotify):
    r = api.post("/api/spotify/complete", json={"pasted": _callback(api, spotify)})
    assert (r.status_code, r.json()) == (200, {"display_name": "Demo User"})
    status = api.get("/api/spotify/status").json()
    assert status["configured"] and status["connected"]
    assert status["display_name"] == "Demo User"
    assert status["expires_on"] > time.strftime("%Y-%m-%d")  # about six months from now


@pytest.mark.parametrize(
    "pasted",
    [
        "",
        "not the address",
        "http://127.0.0.1:8888/callback?code=AQ-code-secret-placeholder-1&state=another-sign-in",
        "http://127.0.0.1:8888/callback?error=access_denied",
    ],
    ids=["empty", "words", "another-sign-in", "declined"],
)
def test_a_failed_sign_in_is_422_with_a_reason_for_the_user(api, spotify, store, pasted):
    _callback(api, spotify)
    r = api.post("/api/spotify/complete", json={"pasted": pasted})
    assert r.status_code == 422
    body = r.json()
    assert list(body) == ["error", "reason"] and body["error"] == "spotify_login"
    assert body["reason"].endswith(".") and "AQ-" not in body["reason"]
    assert store.spotify_auth() is None


def test_a_code_spotify_refuses_is_422_and_nothing_stored(api, spotify, store):
    r = api.post("/api/spotify/complete", json={"pasted": _callback(api, spotify, "AQ-wrong-0001")})
    assert r.status_code == 422 and r.json()["error"] == "spotify_login"
    assert store.spotify_auth() is None


@pytest.mark.parametrize("body", [{}, {"pasted": 5}, {"pasted": None}, {"paste": "x" * 30}])
def test_complete_needs_the_pasted_text(api, body):
    assert api.post("/api/spotify/complete", json=body).status_code == 422


@pytest.mark.parametrize(
    "content",
    [
        json.dumps({"pasted": [f"http://127.0.0.1:8888/callback?code={CODE}"]}),
        json.dumps({"pasted": {"code": CODE}}),
        json.dumps([CODE]),
        f'{{"pasted": "http://127.0.0.1:8888/callback?code={CODE}"',  # cut short: not JSON
    ],
    ids=["list", "object", "not-an-object", "not-json"],
)
def test_a_mis_shaped_paste_is_422_without_echoing_it(api, content):
    r = api.post(
        "/api/spotify/complete", content=content, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422
    assert CODE not in r.text
    for error in r.json()["detail"]:
        assert set(error) <= {"type", "loc", "msg"}
        assert error["loc"][0] == "body" and error["msg"]


def test_logout_signs_out(signed_in, store):
    r = signed_in.post("/api/spotify/logout")
    assert (r.status_code, r.content) == (204, b"")
    assert store.spotify_auth() is None
    assert signed_in.get("/api/spotify/status").json()["connected"] is False
    r = signed_in.get("/api/spotify/playlists")
    assert (r.status_code, r.json()) == (409, {"error": "spotify_not_connected"})


def test_logout_when_signed_out_is_204_too(api):
    assert api.post("/api/spotify/logout").status_code == 204


def _keep_a_play(store) -> None:
    store.remember_spotify_play(SpotifyItem(MIX, "playlist", "Example Mix", None, None), 1.0)


def test_a_new_sign_in_forgets_what_the_hub_played(signed_in, spotify, store):
    # Reconnect, perhaps as another account, without disconnecting first.
    _keep_a_play(store)
    r = signed_in.post("/api/spotify/complete", json={"pasted": _callback(signed_in, spotify)})
    assert r.status_code == 200
    assert store.spotify_history() == []


def test_signing_in_after_spotify_ended_the_sign_in_forgets_what_the_hub_played(
    signed_in, spotify, store
):
    _keep_a_play(store)
    store.clear_spotify_auth()  # as a refused refresh leaves it
    r = signed_in.post("/api/spotify/complete", json={"pasted": _callback(signed_in, spotify)})
    assert r.status_code == 200
    assert store.spotify_history() == []


@pytest.mark.parametrize(
    "pasted",
    [
        "http://127.0.0.1:8888/callback?code=AQ-other&state=not-a-sign-in-in-progress",
        "http://127.0.0.1:8888/callback?error=access_denied&state=x",
        "not the address",
    ],
    ids=["unknown-state", "denied", "malformed"],
)
def test_a_failed_sign_in_keeps_what_the_hub_played(signed_in, store, pasted):
    _keep_a_play(store)
    r = signed_in.post("/api/spotify/complete", json={"pasted": pasted})
    assert r.status_code == 422
    assert len(store.spotify_history()) == 1


def test_a_code_spotify_refuses_keeps_what_the_hub_played(signed_in, spotify, store):
    _keep_a_play(store)
    pasted = _callback(signed_in, spotify, code="AQ-code-spotify-refuses")
    assert signed_in.post("/api/spotify/complete", json={"pasted": pasted}).status_code == 422
    assert len(store.spotify_history()) == 1


def test_logout_forgets_what_the_hub_played(signed_in, ids, store):
    # Another account may sign in next: its Recent mustn't show this one's plays.
    play = {"uri": OTHER_MIX, "title": "Example Mix Two"}
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=play).status_code == 204
    assert store.spotify_history() != []
    assert signed_in.post("/api/spotify/logout").status_code == 204
    assert store.spotify_history() == []


# -- not set up: the hub as create_app builds it without a Client ID -------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/spotify/login", None),
        ("POST", "/api/spotify/complete", {"pasted": "x" * 30}),
        ("GET", "/api/spotify/recent", None),
        ("GET", "/api/spotify/playlists", None),
        ("GET", "/api/spotify/albums", None),
        ("GET", "/api/spotify/liked", None),
        ("GET", "/api/spotify/search?q=example", None),
        ("POST", "/api/groups/{coord}/spotify", {"uri": "liked"}),
    ],
)
def test_without_a_client_id_spotify_is_not_configured(client, ids, fake, method, path, body):
    path = path.format(coord=ids["Patio"])
    r = client.request(method, path, json=body)
    assert (r.status_code, r.json()) == (409, {"error": "spotify_not_configured"})
    assert fake.calls == []


def test_without_a_client_id_status_says_so(client):
    r = client.get("/api/spotify/status")
    assert r.status_code == 200
    assert r.json() == {
        "configured": False,
        "connected": False,
        "display_name": None,
        "expires_on": None,
    }


def test_the_http_client_create_app_makes_is_closed_at_shutdown(
    settings, fake, store, discover, monkeypatch
):
    made: list[httpx.Client] = []

    def http_client() -> httpx.Client:
        made.append(httpx.Client())
        return made[-1]

    monkeypatch.setattr(api_module, "http_client", http_client)
    with TestClient(create_app(fake, store, settings, discover_speakers=discover)):
        assert len(made) == 1 and not made[0].is_closed
    assert made[0].is_closed


def test_the_api_takes_the_real_spotify_and_fake_modes_alike_without_loading_the_fake(store):
    # FAKE mode's Spotify is main's to wire in: the API knows only what it calls.
    http = httpx.Client()
    auth = SpotifyAuth(store, CLIENT_ID, http)
    fake_auth = FakeSpotifyAuth()
    assert isinstance(auth, SpotifySignIn) and isinstance(fake_auth, SpotifySignIn)
    assert isinstance(SpotifyLibrary(auth, http), SpotifyReader)
    assert isinstance(FakeSpotifyLibrary(fake_auth), SpotifyReader)
    http.close()
    code = "import sys, sonos_hub.api; print('sonos_hub.fake_spotify' in sys.modules)"
    loaded = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert loaded.stdout.strip() == "False"


# -- the library -----------------------------------------------------------------------------------


def _item(uri: str, kind: str, title: str, subtitle: str | None, art: str | None) -> dict:
    return {"uri": uri, "kind": kind, "title": title, "subtitle": subtitle, "art_url": art}


def test_recent_is_a_page_of_items(signed_in):
    r = signed_in.get("/api/spotify/recent")
    assert r.status_code == 200
    body = r.json()
    assert body["next_offset"] is None
    assert [(i["uri"], i["kind"]) for i in body["items"]] == [  # the latest played first
        (MIX, "playlist"),
        ("liked", "liked"),
        (SONG_4, "track"),
        ("spotify:album:examplealbum0000000001", "album"),
        ("spotify:track:demotrack0000000000008", "track"),
    ]
    assert body["items"][1] == _item("liked", "liked", "Liked Songs", None, None)


@pytest.mark.parametrize(
    ("path", "spotify_path", "fixture", "first"),
    [
        ("playlists", "/me/playlists", "my_playlists", "Example Mix"),
        ("albums", "/me/albums", "saved_albums", "Example Album"),
        ("liked", "/me/tracks", "saved_tracks", "Example Song One"),
    ],
)
def test_a_library_list_is_a_page_from_the_offset_asked(
    signed_in, spotify, path, spotify_path, fixture, first
):
    more = "https://api.spotify.com/v1/next-page"  # there is a page after this one
    spotify.answers[spotify_path] = _fixture(fixture) | {"next": more}
    r = signed_in.get(f"/api/spotify/{path}?offset=50")
    assert r.status_code == 200
    assert r.json()["items"][0]["title"] == first
    assert r.json()["next_offset"] == 100
    (request,) = spotify.requests
    assert (request.url.path, request.url.params["offset"]) == (f"/v1{spotify_path}", "50")


@pytest.mark.parametrize("path", ["playlists", "albums", "liked"])
def test_a_library_list_starts_at_the_top(signed_in, spotify, path):
    assert signed_in.get(f"/api/spotify/{path}").status_code == 200
    assert spotify.requests[0].url.params["offset"] == "0"


@pytest.mark.parametrize("path", ["playlists", "albums", "liked"])
@pytest.mark.parametrize("offset", ["-1", "ten", "1.5", "100001"])
def test_an_offset_out_of_range_is_422_and_spotify_not_asked(signed_in, spotify, path, offset):
    assert signed_in.get(f"/api/spotify/{path}?offset={offset}").status_code == 422
    assert spotify.requests == []


def test_search_finds_ten_of_each_kind(signed_in, spotify):
    r = signed_in.get("/api/spotify/search", params={"q": "  example mix "})
    assert r.status_code == 200
    body = r.json()
    assert list(body) == ["tracks", "albums", "playlists"]
    assert body["playlists"][0]["uri"] == MIX
    (request,) = spotify.requests
    assert request.url.params["q"] == "example mix"
    assert request.url.params["limit"] == "10"


@pytest.mark.parametrize("q", [None, "", "   ", "x" * 101])
def test_a_search_without_1_to_100_characters_is_422(signed_in, spotify, q):
    params = {} if q is None else {"q": q}
    assert signed_in.get("/api/spotify/search", params=params).status_code == 422
    assert spotify.requests == []


def test_a_search_of_100_characters_is_sent(signed_in, spotify):
    assert signed_in.get("/api/spotify/search", params={"q": "x" * 100}).status_code == 200


# -- Spotify's errors, as codes --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("replies", "status", "error"),
    [
        ([_status(401), _status(401)], 409, "spotify_not_connected"),  # refreshed, refused again
        ([_status(429)], 503, "spotify_busy"),  # no Retry-After: not waited
        ([_status(429, **{"Retry-After": "1"})] * 2, 503, "spotify_busy"),
        ([_status(503)], 503, "spotify_busy"),
        ([_status(403)], 409, "spotify_forbidden"),
        ([_status(400)], 502, "spotify_error"),
        ([httpx.Response(200, text="<html>Example error page</html>")], 502, "spotify_error"),
    ],
    ids=["refused", "rate-limited", "rate-limited-twice", "down", "forbidden", "400", "not-json"],
)
@pytest.mark.parametrize(
    "path",
    [
        "/api/spotify/recent",
        "/api/spotify/playlists",
        "/api/spotify/albums",
        "/api/spotify/liked",
        "/api/spotify/search?q=example",
    ],
)
def test_spotifys_errors_are_codes(signed_in, spotify, path, replies, status, error):
    spotify.ahead = list(replies)
    r = signed_in.get(path)
    assert (r.status_code, r.json()) == (status, {"error": error})


def test_a_refused_refresh_is_not_connected_and_signs_out(signed_in, spotify, store):
    spotify.issued += 1  # Spotify has moved on: the stored refresh token is no longer good
    r = signed_in.get("/api/spotify/playlists")
    assert (r.status_code, r.json()) == (409, {"error": "spotify_not_connected"})
    assert signed_in.get("/api/spotify/status").json()["connected"] is False


def test_spotify_unreachable_is_busy(signed_in, spotify):
    spotify.unreachable = True
    r = signed_in.get("/api/spotify/albums")
    assert (r.status_code, r.json()) == (503, {"error": "spotify_busy"})


# -- playing on a group ----------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_play_spotify_sends_the_uri_to_the_group(signed_in, ids, fake, mode):
    patio = ids["Patio"]
    r = signed_in.post(f"/api/groups/{patio}/spotify", json={"uri": MIX, "mode": mode})
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [("play_spotify", patio, [MIX], mode)]


def test_play_spotify_replaces_by_default_and_the_state_shows_it(signed_in, ids, fake):
    fake.spotify_titles[MIX] = "Example Mix"
    den = ids["Den"]  # a member of the Living Room's group: it is played there
    assert signed_in.post(f"/api/groups/{den}/spotify", json={"uri": MIX}).status_code == 204
    assert fake.calls == [("play_spotify", den, [MIX], "replace")]
    group = next(
        g
        for g in signed_in.get("/api/state").json()["groups"]
        if g["coordinator_uuid"] == ids["Living Room"]
    )
    assert (group["transport"], group["track"]["title"]) == ("PLAYING", "Example Mix")


def test_play_spotify_needs_no_sign_in_for_a_uri(api, ids, fake):
    # The speakers stream with their own Spotify account: only Liked Songs asks Spotify.
    assert api.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": MIX}).status_code == 204


@pytest.mark.parametrize(
    "uri",
    ["spotify:episode:EXAMPLEEPISODE", "spotify:artist:EXAMPLEARTIST", "https://example.com/x"],
)
def test_what_sharelink_cant_add_is_409(signed_in, ids, fake, uri):
    r = signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": uri})
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})
    assert fake.queue(ids["Patio"]) == []


def test_a_uri_the_speaker_refuses_is_409(signed_in, ids, fake):
    fake.spotify_refused.add(MIX)
    r = signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": MIX})
    assert (r.status_code, r.json()) == (409, {"error": "not_supported"})


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"uri": ""},
        {"uri": 5},
        {"uri": MIX, "mode": "shuffle"},
        {"uri": MIX, "mode": None},
        {"uri": "x" * 201},
        {"uri": MIX, "title": ""},
        {"uri": MIX, "title": "   "},
        {"uri": MIX, "title": " \t\n "},
        {"uri": MIX, "title": "x" * 201},
        {"uri": MIX, "title": 5},
        {"uri": MIX, "title": "Example Mix", "subtitle": "x" * 201},
        {"uri": MIX, "title": "Example Mix", "art_url": "http://images.example.com/mix.jpg"},
        {"uri": MIX, "title": "Example Mix", "art_url": "javascript:alert(1)"},
        {"uri": MIX, "title": "Example Mix", "art_url": "https://images.example.com/a b.jpg"},
        {"uri": MIX, "title": "Example Mix", "art_url": "https://example.com/" + "x" * 981},
    ],
)
def test_play_spotify_body_is_checked(signed_in, ids, fake, store, body):
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=body).status_code == 422
    assert fake.calls == []
    assert store.spotify_history() == []


@pytest.mark.parametrize(
    ("title", "subtitle", "kept"),
    [
        ("  Example Mix  ", " Demo User ", ("Example Mix", "Demo User")),
        ("Example Mix", "   ", ("Example Mix", None)),
        ("Example Mix", "", ("Example Mix", None)),
        (" " + "t" * 200 + " ", None, ("t" * 200, None)),
    ],
    ids=["padded", "blank-subtitle", "empty-subtitle", "200-once-stripped"],
)
def test_play_spotify_strips_the_title_and_subtitle(signed_in, ids, store, title, subtitle, kept):
    body = {"uri": MIX, "title": title, "subtitle": subtitle}
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=body).status_code == 204
    (play,) = store.spotify_history()
    assert (play.item.title, play.item.subtitle) == kept


def test_play_spotify_takes_a_title_subtitle_and_art_at_their_longest(signed_in, ids, store):
    art = "https://example.com/" + "x" * 980  # 1000 characters
    body = {"uri": MIX, "title": "t" * 200, "subtitle": "s" * 200, "art_url": art}
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=body).status_code == 204
    assert store.spotify_history()[0].item == SpotifyItem(
        MIX, "playlist", "t" * 200, "s" * 200, art
    )


def test_play_spotify_on_an_unknown_room_is_404(signed_in):
    r = signed_in.post("/api/groups/RINCON_NOPE/spotify", json={"uri": MIX})
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})


def test_play_spotify_on_an_offline_room_is_503(signed_in, ids, fake):
    fake.offline.add(ids["Patio"])
    r = signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": MIX})
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Patio"})


def test_a_speaker_still_adding_is_503_naming_it_and_it_stays_online(
    signed_in, ids, fake, monkeypatch
):
    # It took the add (a long playlist) and hasn't answered yet: no offline room, a clearer text.
    def still_adding(coord, uris, mode):
        raise StillAdding("Patio")

    monkeypatch.setattr(fake, "play_spotify", still_adding)
    r = signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": MIX})
    assert (r.status_code, r.json()) == (503, {"error": "still_adding", "room": "Patio"})
    assert signed_in.get("/api/state").json()["rooms"][ids["Patio"]]["online"]


# -- Recent: what the hub played, with Spotify's history ---------------------------------------


def _recent(api: TestClient) -> list[dict]:
    r = api.get("/api/spotify/recent")
    assert r.status_code == 200
    return r.json()["items"]


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_a_play_with_a_title_is_listed_first_in_recent(signed_in, ids, store, mode):
    art = "https://images.example.com/example-mix-two-640.jpg"
    play = {
        "uri": OTHER_MIX,
        "mode": mode,
        "title": "Example Mix Two",
        "subtitle": "Another Listener",
        "art_url": art,
    }
    before = time.time()
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=play).status_code == 204
    (kept,) = store.spotify_history()
    assert before <= kept.played_at <= time.time()
    items = _recent(signed_in)
    assert items[0] == _item(OTHER_MIX, "playlist", "Example Mix Two", "Another Listener", art)
    assert [i["uri"] for i in items[1:3]] == [MIX, "liked"]  # then Spotify's history


@pytest.mark.parametrize(
    ("uri", "kind"),
    [(MIX, "playlist"), ("spotify:album:demoalbum0000000000001", "album"), (SONG_1, "track")],
)
def test_a_play_is_kept_by_its_kind_and_listed_once(signed_in, ids, uri, kind):
    play = {"uri": uri, "title": "Example Title", "subtitle": None, "art_url": None}
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=play).status_code == 204
    items = _recent(signed_in)
    assert items[0] == _item(uri, kind, "Example Title", None, None)
    assert [i["uri"] for i in items].count(uri) == 1


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_liked_songs_played_are_kept_as_liked_songs(signed_in, ids, store, mode):
    play = {"uri": "liked", "mode": mode, "title": "Play Liked Songs"}
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=play).status_code == 204
    (kept,) = store.spotify_history()
    assert kept.item == SpotifyItem("liked", "liked", "Liked Songs", None, None)


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_liked_songs_without_a_title_are_kept_too(signed_in, ids, store, mode):
    play = {"uri": "liked", "mode": mode}
    assert signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=play).status_code == 204
    assert [p.item.title for p in store.spotify_history()] == ["Liked Songs"]


def test_a_play_without_a_title_isnt_kept(signed_in, ids, store):
    # A client from before Recent kept plays: it sends the URI only.
    r = signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": MIX})
    assert r.status_code == 204
    assert store.spotify_history() == []


def _refuse_mix(fake, spotify, ids) -> None:
    fake.spotify_refused.add(MIX)


def _no_liked_songs(fake, spotify, ids) -> None:
    spotify.answers["/me/tracks"] = _fixture("saved_tracks") | {"items": [], "total": 0}


def _patio_offline(fake, spotify, ids) -> None:
    fake.offline.add(ids["Patio"])


@pytest.mark.parametrize(
    ("change", "room", "play", "status"),
    [
        pytest.param(None, "RINCON_NOPE", {"uri": MIX, "title": "Mix"}, 404, id="unknown-room"),
        pytest.param(_refuse_mix, "Patio", {"uri": MIX, "title": "Mix"}, 409, id="refused"),
        pytest.param(
            None,
            "Patio",
            {"uri": "spotify:episode:EXAMPLEEPISODE", "title": "Example Episode"},
            409,
            id="not-for-sharelink",
        ),
        pytest.param(_no_liked_songs, "Patio", {"uri": "liked"}, 409, id="no-liked-songs"),
        pytest.param(_patio_offline, "Patio", {"uri": MIX, "title": "Mix"}, 503, id="offline"),
    ],
)
def test_a_play_that_fails_isnt_kept(
    signed_in, ids, fake, spotify, store, change, room, play, status
):
    if change is not None:
        change(fake, spotify, ids)
    r = signed_in.post(f"/api/groups/{ids.get(room, room)}/spotify", json=play)
    assert r.status_code == status
    assert store.spotify_history() == []


def test_a_play_the_hub_cant_keep_still_plays_and_is_204(
    signed_in, ids, fake, store, monkeypatch, caplog
):
    # The music has started: a full disk or a locked database costs Recent only.
    def failing(item, played_at):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "remember_spotify_play", failing)
    play = {"uri": MIX, "title": "Example Title"}
    with caplog.at_level(logging.WARNING, logger="sonos_hub.api"):
        r = signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json=play)
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls == [("play_spotify", ids["Patio"], [MIX], "replace")]
    assert "couldn't keep a Spotify play for Recent" in caplog.text
    assert "examplemix" not in caplog.text and "Example Title" not in caplog.text


def test_liked_songs_signed_out_arent_kept(api, ids, store):
    r = api.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": "liked"})
    assert (r.status_code, r.json()) == (409, {"error": "spotify_not_connected"})
    assert store.spotify_history() == []


def test_recent_signed_out_is_409_whatever_the_hub_played(api, ids, store):
    store.remember_spotify_play(SpotifyItem(MIX, "playlist", "Example Mix", None, None), 1.0)
    r = api.get("/api/spotify/recent")
    assert (r.status_code, r.json()) == (409, {"error": "spotify_not_connected"})


# -- Liked Songs: the first plays at once, the rest follow -----------------------------------------


def test_liked_songs_play_the_first_now_and_queue_the_rest_after(signed_in, ids, fake, caplog):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    patio = ids["Patio"]
    r = signed_in.post(f"/api/groups/{patio}/spotify", json={"uri": "liked", "mode": "replace"})
    assert (r.status_code, r.content) == (204, b"")
    assert fake.calls[0] == ("play_spotify", patio, [SONG_1], "replace")
    _eventually(lambda: len(fake.calls) == 2)
    assert fake.calls[1] == ("play_spotify", patio, [SONG_4], "end")
    _eventually(lambda: "queued 2 of 2 liked tracks" in caplog.text)


@pytest.mark.parametrize(
    ("mode", "order"),
    [("next", [SONG_1, SONG_4, "A", "B"]), ("end", ["A", "B", SONG_1, SONG_4])],
)
def test_liked_songs_as_next_or_at_the_end_are_queued_one_by_one_after_the_204(
    signed_in, ids, fake, caplog, mode, order
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    patio = ids["Patio"]
    fake.queues[patio] = [QueueItem(i, t, None, None) for i, t in enumerate("AB")]
    r = signed_in.post(f"/api/groups/{patio}/spotify", json={"uri": "liked", "mode": mode})
    assert r.status_code == 204
    _eventually(lambda: "queued 2 of 2 liked tracks" in caplog.text)
    assert [e.title for e in fake.queue(patio)] == order  # titled by URI: no titles given
    assert all(len(uris) == 1 for _, _, uris, _ in fake.calls)  # each add on its own


def test_liked_songs_ask_spotify_for_the_newest_100_that_can_play(signed_in, ids, spotify):
    signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": "liked"})
    (request,) = spotify.requests
    assert request.url.path == "/v1/me/tracks"
    assert request.url.params["market"] == "from_token"


def test_a_liked_song_the_speaker_refuses_is_skipped(signed_in, ids, fake, caplog):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    fake.spotify_refused.add(SONG_4)
    patio = ids["Patio"]
    assert signed_in.post(f"/api/groups/{patio}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: "queued 1 of 2 liked tracks" in caplog.text)
    assert [entry.title for entry in fake.queue(patio)] == [SONG_1]


def test_liked_songs_failing_in_the_background_are_logged_not_raised(
    signed_in, ids, fake, caplog, monkeypatch
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    held = Held(fake, monkeypatch)
    patio = ids["Patio"]
    assert signed_in.post(f"/api/groups/{patio}/spotify", json={"uri": "liked"}).status_code == 204
    fake.offline.add(patio)  # unplugged after the first song started
    held.let_one()
    _eventually(lambda: "queueing liked tracks failed after 1 of 2" in caplog.text)
    fake.offline.discard(patio)
    assert [entry.title for entry in fake.queue(patio)] == [SONG_1]
    assert "demotrack" not in caplog.text  # no URI in the log


def test_liked_songs_when_signed_out_are_409_and_nothing_plays(api, ids, fake):
    r = api.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": "liked"})
    assert (r.status_code, r.json()) == (409, {"error": "spotify_not_connected"})
    assert fake.calls == []


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_no_liked_songs_is_409_of_its_own(signed_in, ids, fake, spotify, mode):
    # Not "isn't supported for this source": the owner's Liked Songs is empty.
    spotify.answers["/me/tracks"] = _fixture("saved_tracks") | {"items": [], "total": 0}
    r = signed_in.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": "liked", "mode": mode})
    assert (r.status_code, r.json()) == (409, {"error": "spotify_liked_empty"})
    assert fake.calls == []


@pytest.mark.parametrize("mode", ["next", "end"])
def test_liked_songs_for_the_background_check_the_room_first(signed_in, ids, fake, mode):
    body = {"uri": "liked", "mode": mode}
    r = signed_in.post("/api/groups/RINCON_NOPE/spotify", json=body)
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})
    fake.offline.add(ids["Living Room"])
    signed_in.post(f"/api/groups/{ids['Patio']}/pause")  # the state is read again after it
    r = signed_in.post(f"/api/groups/{ids['Den']}/spotify", json=body)  # Living Room leads Den
    assert (r.status_code, r.json()) == (503, {"error": "unreachable", "room": "Living Room"})
    assert [c for c in fake.calls if c[0] == "play_spotify"] == []


# -- a newer request, or shutdown, stops Liked Songs being queued ----------------------------------

LIKED_PREFIX = "spotify:track:demotrack"  # every liked song's URI here, real stack and FAKE


def _liked_add(call: tuple) -> bool:
    """Whether a gateway call is one of Liked Songs' background adds."""
    return (
        call[0] == "play_spotify" and call[3] != "replace" and call[2][0].startswith(LIKED_PREFIX)
    )


class Held:
    """The gateway's play_spotify, with each of Liked Songs' background adds held until
    `let_one()`: a speaker slow to add. `started` and `finished` count the held adds."""

    def __init__(self, gateway, monkeypatch) -> None:
        self._tokens = threading.Semaphore(0)
        self.started = self.finished = 0
        real = gateway.play_spotify

        def play_spotify(coord: str, uris: list[str], mode: str) -> int:
            if mode == "replace" or not uris[0].startswith(LIKED_PREFIX):
                return real(coord, uris, mode)
            self.started += 1
            assert self._tokens.acquire(timeout=5), "a held add was never let through"
            try:
                return real(coord, uris, mode)
            finally:
                self.finished += 1

        monkeypatch.setattr(gateway, "play_spotify", play_spotify)

    def let_one(self) -> None:
        self._tokens.release()

    def let_all(self) -> None:
        for _ in range(200):
            self._tokens.release()

    def while_held[T](self, act: Callable[[], T], grace: float = 0) -> T:
        """`act()` from another thread, the held adds let through one at a time till it is done:
        whenever it comes, the background run is mid-add or between adds. With a `grace`, none is
        let through for that long first, so an `act` that doesn't wait for the add in flight is
        done before it."""
        with ThreadPoolExecutor(1) as pool:
            done = pool.submit(act)
            done_in_grace = threading.Event()
            done.add_done_callback(lambda _: done_in_grace.set())
            done_in_grace.wait(grace)
            while not done.done():
                if self.started > self.finished:
                    self.let_one()
                time.sleep(0.01)
            return done.result()


def _newer(c: TestClient, coord: str, what: str) -> tuple[str, ...]:
    """Send a request that changes the group's source or queue; the gateway call it makes."""
    url = f"/api/groups/{coord}"
    match what:
        case "spotify-replace" | "spotify-next" | "spotify-end":
            mode = what.removeprefix("spotify-")
            r = c.post(f"{url}/spotify", json={"uri": MIX, "mode": mode})
            call = ("play_spotify", coord, [MIX], mode)
        case "favorite":
            r = c.post(f"{url}/favorite", json={"id": "FV:2/2"})
            call = ("play_favorite", coord, "FV:2/2")
        case "station":
            st = c.post("/api/stations", json={"name": "Example FM", "url": "http://example.com/s"})
            r = c.post(f"{url}/station", json={"id": st.json()["id"]})
            call = ("play_uri", coord, "http://example.com/s", "Example FM", True)
        case "queue-play":
            r = c.post(f"{url}/queue/play", json={"index": 0})
            call = ("play_from_queue", coord, 0)
        case "queue-clear":
            r = c.delete(f"{url}/queue")
            call = ("clear_queue", coord)
    assert r.status_code == 204, r.text
    return call


@pytest.mark.parametrize(
    "newer",
    [
        "spotify-replace",
        "spotify-next",
        "spotify-end",
        "favorite",
        "station",
        "queue-play",
        "queue-clear",
    ],
)
@pytest.mark.parametrize("mode", ["replace", "next", "end"])
def test_a_newer_request_for_the_group_stops_liked_songs_being_queued(
    fake_hub, ids, monkeypatch, caplog, mode, newer
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    gateway = fake_hub.app.state.gateway
    held = Held(gateway, monkeypatch)
    living, den = ids["Living Room"], ids["Den"]
    r = fake_hub.post(f"/api/groups/{living}/spotify", json={"uri": "liked", "mode": mode})
    assert r.status_code == 204
    _eventually(lambda: held.started == 1)  # the run is mid-add
    # Sent to Den, which Living Room leads: the same group, so the same run is stopped.
    call = held.while_held(lambda: _newer(fake_hub, den, newer))
    held.let_all()
    _eventually(lambda: "stopped queuing liked tracks: newer request" in caplog.text)
    after = gateway.calls[gateway.calls.index(call) + 1 :]
    assert not any(_liked_add(c) for c in after)
    assert len([c for c in gateway.calls if _liked_add(c)]) < 74
    if newer == "spotify-replace":
        titles = [e["title"] for e in fake_hub.get(f"/api/groups/{living}/queue").json()]
        assert titles == ["Example Mix"]  # no liked song after the playlist


def test_a_request_for_another_group_leaves_liked_songs_being_queued(
    fake_hub, ids, monkeypatch, caplog
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    gateway = fake_hub.app.state.gateway
    held = Held(gateway, monkeypatch)
    patio = ids["Patio"]
    assert fake_hub.post(f"/api/groups/{patio}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: held.started == 1)
    held.while_held(lambda: _newer(fake_hub, ids["Living Room"], "spotify-replace"))
    held.let_all()
    _eventually(lambda: "queued 75 of 75 liked tracks" in caplog.text)
    assert "stopped" not in caplog.text


def test_renaming_a_room_mid_run_neither_waits_for_nor_stops_liked_songs(
    fake_hub, ids, monkeypatch, caplog
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    held = Held(fake_hub.app.state.gateway, monkeypatch)
    living = ids["Living Room"]
    assert fake_hub.post(f"/api/groups/{living}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: held.started == 1)  # an add is in flight, holding the group's lock
    with ThreadPoolExecutor(1) as pool:
        rename = pool.submit(fake_hub.post, f"/api/rooms/{living}/name", json={"name": "Library"})
        assert rename.result(timeout=2).status_code == 204
        assert held.finished == 0  # done while the add was still held
    held.let_all()
    _eventually(lambda: "queued 75 of 75 liked tracks" in caplog.text)
    assert "stopped" not in caplog.text


def test_joining_another_group_mid_run_stops_liked_songs_being_queued(
    fake_hub, ids, monkeypatch, caplog
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    gateway = fake_hub.app.state.gateway
    held = Held(gateway, monkeypatch)
    patio, living = ids["Patio"], ids["Living Room"]
    gateway.queues[living] = [QueueItem(i, t, None, None) for i, t in enumerate("AB")]
    assert fake_hub.post(f"/api/groups/{patio}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: held.started == 1)
    # Patio joins the Living Room's group, then a playlist replaces that group's queue: the
    # adds addressed to Patio would now go to that queue. The join waits for the add in flight,
    # which so lands in Patio's own queue, gone with the join.
    join = held.while_held(
        lambda: fake_hub.post(f"/api/rooms/{patio}/join", json={"coordinator": living}), grace=0.3
    )
    assert join.status_code == 204
    _eventually(lambda: held.started == held.finished)
    titles = [e["title"] for e in fake_hub.get(f"/api/groups/{living}/queue").json()]
    assert titles == ["A", "B"]
    call = held.while_held(lambda: _newer(fake_hub, living, "spotify-replace"))
    held.let_all()
    _eventually(lambda: "stopped queuing liked tracks" in caplog.text)
    assert not any(_liked_add(c) for c in gateway.calls[gateway.calls.index(call) + 1 :])
    titles = [e["title"] for e in fake_hub.get(f"/api/groups/{living}/queue").json()]
    assert titles == ["Example Mix"]


@pytest.mark.parametrize(
    "regroup",
    [
        lambda c, ids: c.post(f"/api/rooms/{ids['Den']}/unjoin"),
        lambda c, ids: c.post(f"/api/rooms/{ids['Patio']}/join", json={"coordinator": ids["Den"]}),
        lambda c, ids: c.post("/api/party"),
    ],
    ids=["unjoin", "join", "party"],
)
def test_regrouping_the_group_through_the_hub_stops_liked_songs_being_queued(
    fake_hub, ids, monkeypatch, caplog, regroup
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    gateway = fake_hub.app.state.gateway
    held = Held(gateway, monkeypatch)
    living = ids["Living Room"]
    assert fake_hub.post(f"/api/groups/{living}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: held.started == 1)
    assert held.while_held(lambda: regroup(fake_hub, ids)).status_code == 204
    held.let_all()
    _eventually(lambda: "stopped queuing liked tracks: newer request" in caplog.text)


@pytest.mark.parametrize("change", ["pair", "separate"])
def test_pairing_or_separating_the_groups_room_stops_liked_songs_being_queued(
    fake_hub, ids, monkeypatch, caplog, change
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    gateway = fake_hub.app.state.gateway
    living, den = ids["Living Room"], ids["Den"]
    gateway.unjoin(den)  # Living Room and Den, two Play:3s, each on its own
    gateway.unjoin(ids["Kitchen"])
    if change == "separate":
        gateway.create_stereo_pair(living, den)
    groups = 4 if change == "pair" else 3
    _eventually(lambda: len(fake_hub.get("/api/state").json()["groups"]) == groups)
    held = Held(gateway, monkeypatch)
    assert fake_hub.post(f"/api/groups/{living}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: held.started == 1)
    if change == "pair":
        request = partial(fake_hub.post, "/api/pairs", json={"left": den, "right": living})
    else:
        request = partial(fake_hub.delete, f"/api/pairs/{living}")
    assert held.while_held(request).is_success
    held.let_all()
    _eventually(lambda: "stopped queuing liked tracks: newer request" in caplog.text)


def test_a_group_changed_outside_the_hub_stops_liked_songs_being_queued(
    fake_hub, ids, monkeypatch, caplog
):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    gateway = fake_hub.app.state.gateway
    held = Held(gateway, monkeypatch)
    patio, living = ids["Patio"], ids["Living Room"]
    assert fake_hub.post(f"/api/groups/{patio}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: held.started == 1)
    gateway.join(patio, living)  # in the Sonos app: the hub hears of it by an event

    def regrouped() -> bool:
        groups = fake_hub.get("/api/state").json()["groups"]
        return any(g["coordinator_uuid"] == living and patio in g["room_uuids"] for g in groups)

    _eventually(regrouped)
    held.let_all()
    _eventually(lambda: "stopped queuing liked tracks: group changed" in caplog.text)
    assert len([c for c in gateway.calls if _liked_add(c)]) == 1  # only the add in flight


def test_shutdown_waits_for_the_add_in_flight_only(settings, monkeypatch, caplog, read_once):
    caplog.set_level(logging.INFO, logger="sonos_hub.api")
    app = build_app(settings)
    gateway = app.state.gateway
    held = Held(gateway, monkeypatch)
    close = gateway.close
    monkeypatch.setattr(gateway, "close", lambda: (gateway.calls.append(("close",)), close()))
    client = TestClient(app)
    read_once(client.__enter__())
    patio = next(u for u, r in gateway.snapshot().rooms.items() if r.name == "Patio")
    assert client.post(f"/api/groups/{patio}/spotify", json={"uri": "liked"}).status_code == 204
    _eventually(lambda: held.started == 1)
    held.while_held(lambda: client.__exit__(None, None, None))
    assert "stopped queuing liked tracks: shutting down" in caplog.text
    assert held.started == held.finished  # the add in flight was waited for...
    assert held.finished < 74  # ...but not the rest
    assert gateway.calls[-1] == ("close",)  # and the speakers were let go after it


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/groups/RINCON_NOPE/spotify", {"uri": MIX}),
        ("/api/groups/RINCON_NOPE/spotify", {"uri": "liked"}),
        ("/api/groups/RINCON_NOPE/spotify", {"uri": "liked", "mode": "end"}),
        ("/api/groups/RINCON_NOPE/favorite", {"id": "FV:2/1"}),
        ("/api/groups/RINCON_NOPE/queue/play", {"index": 0}),
        ("/api/rooms/RINCON_NOPE/join", {"coordinator": "{Living Room}"}),
        ("/api/rooms/{Patio}/join", {"coordinator": "RINCON_NOPE"}),
        ("/api/rooms/RINCON_NOPE/unjoin", None),
    ],
)
def test_a_request_for_an_unknown_room_keeps_no_count_for_it(signed_in, ids, fake, path, body):
    def fill(text: str) -> str:
        return text.replace("{Living Room}", ids["Living Room"]).replace("{Patio}", ids["Patio"])

    body = {k: fill(v) if isinstance(v, str) else v for k, v in (body or {}).items()} or None
    r = signed_in.post(fill(path), json=body)
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})
    assert signed_in.app.state.group_requests.keys() == set()
    assert fake.calls == []


def test_a_request_for_an_unknown_room_to_clear_keeps_no_count(signed_in):
    r = signed_in.delete("/api/groups/RINCON_NOPE/queue")
    assert (r.status_code, r.json()) == (404, {"error": "unknown_room"})
    assert signed_in.app.state.group_requests.keys() == set()


def test_a_request_is_counted_for_the_group_by_its_coordinator(signed_in, ids):
    assert signed_in.post(f"/api/groups/{ids['Den']}/favorite", json={"id": "FV:2/1"}).is_success
    assert signed_in.app.state.group_requests.keys() == {ids["Living Room"]}


# -- the guard -------------------------------------------------------------------------------------

FOREIGN = {"Origin": "http://evil.example"}


def test_a_foreign_page_cant_sign_in_out_or_play(signed_in, spotify, store, ids, fake):
    for path, body in [
        ("/api/spotify/login", None),
        ("/api/spotify/complete", {"pasted": _callback(signed_in, spotify)}),
        ("/api/spotify/logout", None),
        (f"/api/groups/{ids['Patio']}/spotify", {"uri": MIX}),
        (f"/api/groups/{ids['Patio']}/spotify", {"uri": "liked"}),
    ]:
        r = signed_in.post(path, json=body, headers=FOREIGN)
        assert (r.status_code, r.json()) == (403, {"error": "forbidden_origin"}), path
    assert len(store.pending_states()) == 1  # only _callback's own, sent from the hub's page
    assert signed_in.get("/api/spotify/status").json()["connected"] is True
    assert fake.calls == []


@pytest.mark.parametrize(
    "path",
    [
        "/api/spotify/status",
        "/api/spotify/recent",
        "/api/spotify/playlists",
        "/api/spotify/albums",
        "/api/spotify/liked",
        "/api/spotify/search?q=example",
    ],
)
def test_a_rebound_host_cant_read_spotify(signed_in, spotify, path):
    r = signed_in.get(path, headers={"Host": "evil.example"})
    assert (r.status_code, r.json()) == (400, {"error": "bad_host"})
    assert spotify.requests == []


def test_a_same_origin_post_is_let_through(signed_in, ids):
    r = signed_in.post(
        f"/api/groups/{ids['Patio']}/spotify",
        json={"uri": MIX},
        headers={"Origin": "http://testserver"},
    )
    assert r.status_code == 204


# -- secrets ---------------------------------------------------------------------------------------


def test_no_code_verifier_or_token_is_in_any_response(api, spotify, ids, caplog):
    caplog.set_level(logging.DEBUG)
    bodies: list[str] = []

    def send(method: str, path: str, body: dict | None = None) -> httpx.Response:
        r = api.request(method, path, json=body)
        bodies.append(r.text)
        return r

    send("GET", "/api/spotify/status")
    send("POST", "/api/spotify/complete", {"pasted": _callback(api, spotify, "AQ-wrong-0001")})
    send("POST", "/api/spotify/complete", {"pasted": "AQ-code-secret-placeholder-1"})  # bare
    assert send("POST", "/api/spotify/complete", {"pasted": _callback(api, spotify)}).is_success
    bodies.append(api.post("/api/spotify/login").text)  # the consent page's address
    for path in ("status", "recent", "playlists", "albums", "liked", "search?q=example"):
        assert send("GET", f"/api/spotify/{path}").is_success
    send("POST", f"/api/groups/{ids['Patio']}/spotify", {"uri": "liked"})
    spotify.ahead = [_status(401), _status(401)]
    send("GET", "/api/spotify/playlists")
    spotify.issued += 1  # the refresh token is refused from here on
    send("GET", "/api/spotify/albums")
    send("POST", "/api/spotify/logout")

    assert len(spotify.verifiers) == 2 and spotify.issued >= 2
    secrets = [CODE, "AQ-wrong-0001", "access-secret", "refresh-secret", *spotify.verifiers]
    for secret in secrets:
        assert all(secret not in body for body in bodies), secret
        assert secret not in caplog.text, secret


# -- the FAKE hub: Spotify offline -----------------------------------------------------------------


@pytest.fixture
def fake_hub(settings, monkeypatch, read_once):
    """The hub as `sonos-hub` builds it with SONOS_HUB_FAKE=1, unable to reach any network."""

    def no_network(*args, **kwargs):
        raise AssertionError("FAKE mode touched the network")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    app = build_app(settings)
    with TestClient(app) as c:
        yield read_once(c)


def test_fake_hub_starts_signed_in_as_demo_user(fake_hub):
    status = fake_hub.get("/api/spotify/status").json()
    assert (status["configured"], status["connected"]) == (True, True)
    assert status["display_name"] == "Demo User"
    # A fixed day, whatever today is: the README's screenshots don't change from run to run.
    assert status["expires_on"] == "2027-06-01"


def test_fake_hub_has_a_placeholder_library(fake_hub):
    playlists = fake_hub.get("/api/spotify/playlists").json()
    assert "Example Mix" in [p["title"] for p in playlists["items"]]
    assert {p["kind"] for p in playlists["items"]} == {"playlist"}
    albums = fake_hub.get("/api/spotify/albums").json()
    assert "Demo Album" in [a["title"] for a in albums["items"]]
    recent = fake_hub.get("/api/spotify/recent").json()
    kinds = [i["kind"] for i in recent["items"]]
    assert "liked" in kinds and "playlist" in kinds and "album" in kinds and "track" in kinds
    assert recent["next_offset"] is None


def test_fake_hub_has_two_pages_of_liked_songs(fake_hub):
    first = fake_hub.get("/api/spotify/liked").json()
    assert len(first["items"]) == 50 and first["next_offset"] == 50
    second = fake_hub.get("/api/spotify/liked?offset=50").json()
    assert 10 <= len(second["items"]) < 50 and second["next_offset"] is None
    uris = [t["uri"] for t in first["items"] + second["items"]]
    assert len(set(uris)) == len(uris) and all(u.startswith("spotify:track:") for u in uris)


def test_fake_hub_searches_its_placeholder_library(fake_hub):
    found = fake_hub.get("/api/spotify/search", params={"q": "example"}).json()
    assert list(found) == ["tracks", "albums", "playlists"]
    assert "Example Mix" in [p["title"] for p in found["playlists"]]
    assert all(len(items) <= 10 for items in found.values())
    demo = fake_hub.get("/api/spotify/search", params={"q": "DEMO SONG"}).json()
    assert len(demo["tracks"]) == 10
    nothing = fake_hub.get("/api/spotify/search", params={"q": "no such thing"}).json()
    assert nothing == {"tracks": [], "albums": [], "playlists": []}


def test_fake_hub_can_sign_out_and_in_again(fake_hub):
    assert fake_hub.post("/api/spotify/logout").status_code == 204
    assert fake_hub.get("/api/spotify/status").json()["connected"] is False
    r = fake_hub.get("/api/spotify/recent")
    assert (r.status_code, r.json()) == (409, {"error": "spotify_not_connected"})
    url = fake_hub.post("/api/spotify/login").json()["url"]
    assert url.startswith("http")
    r = fake_hub.post("/api/spotify/complete", json={"pasted": "too short"})
    assert r.status_code == 422 and r.json()["error"] == "spotify_login"
    assert r.json()["reason"].endswith(".")
    r = fake_hub.post("/api/spotify/complete", json={"pasted": url})
    assert (r.status_code, r.json()) == (200, {"display_name": "Demo User"})
    assert fake_hub.get("/api/spotify/recent").status_code == 200
    assert fake_hub.get("/api/spotify/status").json()["expires_on"] == "2027-06-01"


def test_fake_hub_plays_its_playlists_by_title(fake_hub, ids):
    mix = next(
        p
        for p in fake_hub.get("/api/spotify/playlists").json()["items"]
        if p["title"] == "Example Mix"
    )
    patio = ids["Patio"]
    assert (
        fake_hub.post(f"/api/groups/{patio}/spotify", json={"uri": mix["uri"]}).status_code == 204
    )
    group = next(
        g for g in fake_hub.get("/api/state").json()["groups"] if g["coordinator_uuid"] == patio
    )
    assert (group["transport"], group["track"]["title"]) == ("PLAYING", "Example Mix")
    assert [e["title"] for e in fake_hub.get(f"/api/groups/{patio}/queue").json()] == [
        "Example Mix"
    ]


def test_fake_hub_plays_liked_songs_and_queues_them_all(fake_hub, ids):
    liked = fake_hub.get("/api/spotify/liked").json()["items"]
    liked += fake_hub.get("/api/spotify/liked?offset=50").json()["items"]
    patio = ids["Patio"]
    assert fake_hub.post(f"/api/groups/{patio}/spotify", json={"uri": "liked"}).status_code == 204

    def titles() -> list[str]:
        return [e["title"] for e in fake_hub.get(f"/api/groups/{patio}/queue").json()]

    _eventually(lambda: len(titles()) == len(liked))
    assert titles() == [t["title"] for t in liked]


def test_fake_hub_lists_a_playlist_it_played_first_in_recent(fake_hub, ids):
    road_trip = next(
        p
        for p in fake_hub.get("/api/spotify/playlists").json()["items"]
        if p["title"] == "Road Trip Example"
    )
    assert road_trip["uri"] not in [i["uri"] for i in _recent(fake_hub)]
    play = {k: road_trip[k] for k in ("uri", "title", "subtitle", "art_url")}
    r = fake_hub.post(f"/api/groups/{ids['Patio']}/spotify", json=play)
    assert r.status_code == 204
    assert _recent(fake_hub)[0] == road_trip


def test_fake_hub_lists_liked_songs_it_played_first_in_recent(fake_hub, ids):
    assert _recent(fake_hub)[0]["title"] == "Example Mix"
    r = fake_hub.post(f"/api/groups/{ids['Patio']}/spotify", json={"uri": "liked"})
    assert r.status_code == 204
    items = _recent(fake_hub)
    assert items[0] == _item("liked", "liked", "Liked Songs", None, None)
    assert [i["uri"] for i in items].count("liked") == 1


def test_fake_hub_forgets_what_it_played_at_logout(fake_hub, ids):
    album = _recent(fake_hub)[2]
    play = {k: album[k] for k in ("uri", "title", "subtitle", "art_url")}
    assert fake_hub.post(f"/api/groups/{ids['Patio']}/spotify", json=play).status_code == 204
    assert _recent(fake_hub)[0] == album
    assert fake_hub.post("/api/spotify/logout").status_code == 204
    url = fake_hub.post("/api/spotify/login").json()["url"]
    assert fake_hub.post("/api/spotify/complete", json={"pasted": url}).status_code == 200
    assert _recent(fake_hub)[0]["title"] == "Example Mix"


def test_fake_hub_forgets_what_it_played_at_reconnect(fake_hub, ids):
    album = _recent(fake_hub)[2]
    play = {k: album[k] for k in ("uri", "title", "subtitle", "art_url")}
    assert fake_hub.post(f"/api/groups/{ids['Patio']}/spotify", json=play).status_code == 204
    assert fake_hub.post("/api/spotify/complete", json={"pasted": "too short"}).status_code == 422
    assert _recent(fake_hub)[0] == album  # a failed sign-in keeps it
    url = fake_hub.post("/api/spotify/login").json()["url"]
    assert fake_hub.post("/api/spotify/complete", json={"pasted": url}).status_code == 200
    assert _recent(fake_hub)[0]["title"] == "Example Mix"
