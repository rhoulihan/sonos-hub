import base64
import hashlib
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest

from sonos_hub.spotify_auth import (
    AUTHORIZE_URL,
    ME_URL,
    REDIRECT_URI,
    SCOPES,
    TOKEN_URL,
    SpotifyAuth,
    http_client,
)
from sonos_hub.spotify_errors import (
    SpotifyBusy,
    SpotifyLoginError,
    SpotifyNotConfigured,
    SpotifyNotConnected,
)
from sonos_hub.store import SpotifyAuthRow

CLIENT_ID = "example-client-id"
# The code Spotify's consent page hands back, in the callback address (real ones are far longer).
CODE = "AQ-code-secret-1-placeholder"
START = datetime(2026, 12, 7, 12, tzinfo=UTC).timestamp()


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> float:
        return self.now


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _error(status: int, error: str) -> httpx.Response:
    return httpx.Response(status, json={"error": error, "error_description": "Placeholder"})


class FakeSpotify:
    """Spotify's token endpoint and /v1/me behind an httpx.MockTransport.

    It swaps CODE for tokens when the verifier sent matches `challenge` (the last begin()'s), and
    refreshes with the refresh token it last issued. `fail` answers every request instead.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.challenge: str | None = None
        self.refresh_token = "refresh-secret-1"  # the one a refresh is accepted with
        self.rotate = True  # a refresh issues a new refresh token too
        self.issued = 1  # the number in the last access token issued
        self.me: dict = {"id": "demo-user", "display_name": "Demo User"}
        self.me_status = 200
        self.verifiers: list[str] = []  # every verifier sent, for the secrets check
        self.delay = 0.0
        self.fail: Callable[[httpx.Request], httpx.Response] | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            form = dict(parse_qsl(request.content.decode()))
            self.verifiers += [form["code_verifier"]] if "code_verifier" in form else []
        time.sleep(self.delay)
        if self.fail is not None:
            return self.fail(request)
        if request.method == "POST" and request.url == TOKEN_URL:
            return self._token(dict(parse_qsl(request.content.decode())))
        if request.method == "GET" and request.url == ME_URL:
            if request.headers.get("Authorization") != f"Bearer access-secret-{self.issued}":
                return httpx.Response(401, json={"error": {"status": 401}})
            if self.me_status != 200:
                return httpx.Response(self.me_status, json={"error": {"status": self.me_status}})
            return httpx.Response(200, json=self.me)
        return httpx.Response(404)

    def _token(self, form: dict[str, str]) -> httpx.Response:
        if form.get("client_id") != CLIENT_ID:
            return _error(400, "invalid_client")
        if form.get("grant_type") == "authorization_code":
            if (
                form.get("code") != CODE
                or form.get("redirect_uri") != REDIRECT_URI
                or _challenge(form.get("code_verifier", "")) != self.challenge
            ):
                return _error(400, "invalid_grant")
            return httpx.Response(
                200,
                json={
                    "access_token": "access-secret-1",
                    "token_type": "Bearer",
                    "scope": SCOPES,
                    "expires_in": 3600,
                    "refresh_token": "refresh-secret-1",
                },
            )
        if form.get("grant_type") == "refresh_token":
            if form.get("refresh_token") != self.refresh_token:
                return _error(400, "invalid_grant")
            self.issued += 1
            body = {
                "access_token": f"access-secret-{self.issued}",
                "token_type": "Bearer",
                "expires_in": 3600,
            }
            if self.rotate:
                self.refresh_token = body["refresh_token"] = f"refresh-secret-{self.issued}"
            return httpx.Response(200, json=body)
        return _error(400, "unsupported_grant_type")

    def forms(self, grant_type: str) -> list[dict[str, str]]:
        """The token requests made with this grant type, as forms."""
        forms = [dict(parse_qsl(r.content.decode())) for r in self.requests if r.url == TOKEN_URL]
        return [f for f in forms if f.get("grant_type") == grant_type]


def _query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def _begin(auth: SpotifyAuth, spotify: FakeSpotify) -> str:
    """Start a sign-in that Spotify will grant CODE for; its state."""
    query = _query(auth.begin())
    spotify.challenge = query["code_challenge"]
    return query["state"]


def _callback(state: str, code: str = CODE) -> str:
    return f"http://127.0.0.1:8888/callback?code={code}&state={state}"


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def spotify():
    return FakeSpotify()


@pytest.fixture
def http(spotify):
    with httpx.Client(transport=httpx.MockTransport(spotify.handler)) as client:
        yield client


@pytest.fixture
def auth(store, http, clock):
    return SpotifyAuth(store, CLIENT_ID, http, clock=clock)


@pytest.fixture
def connected(auth, spotify):
    """`auth`, signed in at START."""
    assert auth.complete(_callback(_begin(auth, spotify))) == "Demo User"
    spotify.requests.clear()
    return auth


# -- begin ---------------------------------------------------------------------------------------


def test_begin_gives_spotifys_consent_page_with_a_pkce_challenge(auth, store, clock):
    url = auth.begin()
    assert url.startswith(AUTHORIZE_URL + "?")
    assert AUTHORIZE_URL == "https://accounts.spotify.com/authorize"
    query = _query(url)
    assert query["client_id"] == CLIENT_ID
    assert query["response_type"] == "code"
    assert query["redirect_uri"] == "http://127.0.0.1:8888/callback"
    assert query["scope"] == (
        "user-read-recently-played playlist-read-private playlist-read-collaborative"
        " user-library-read"
    )
    assert query["code_challenge_method"] == "S256"
    verifier = store.take_pending(query["state"], now=clock.now)  # stored with its state
    assert verifier is not None and 43 <= len(verifier) <= 128
    assert query["code_challenge"] == _challenge(verifier)


def test_each_begin_has_its_own_state_and_verifier(auth, store, clock):
    first, second = _query(auth.begin()), _query(auth.begin())
    assert first["state"] != second["state"]
    assert first["code_challenge"] != second["code_challenge"]
    assert store.pending_states(now=clock.now) == [second["state"], first["state"]]


def test_begin_makes_no_request(auth, spotify):
    auth.begin()
    assert spotify.requests == []


# -- complete ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "paste",
    [
        _callback,
        lambda state: _callback(state).removeprefix("http://"),  # as some address bars show it
        lambda state: f"  {_callback(state)}\n",
        lambda state: CODE,  # the code alone: the one sign-in in progress is the one
    ],
    ids=["address", "address-without-scheme", "with-whitespace", "bare-code"],
)
def test_complete_signs_in_with_the_pasted_address(auth, spotify, store, clock, paste):
    state = _begin(auth, spotify)
    assert auth.complete(paste(state)) == "Demo User"
    (form,) = spotify.forms("authorization_code")
    assert form["code"] == CODE
    assert form["redirect_uri"] == REDIRECT_URI
    assert form["client_id"] == CLIENT_ID
    assert _challenge(form["code_verifier"]) == spotify.challenge
    row = store.spotify_auth()
    assert (row.access_token, row.refresh_token) == ("access-secret-1", "refresh-secret-1")
    assert (row.authorised_at, row.access_expires_at) == (START, START + 3600)
    assert row.display_name == "Demo User"
    assert store.pending_states(now=clock.now) == []  # the state is used up


def test_complete_reads_the_profile_with_the_new_access_token(auth, spotify):
    auth.complete(_callback(_begin(auth, spotify)))
    (me,) = [r for r in spotify.requests if r.url == ME_URL]
    assert me.headers["Authorization"] == "Bearer access-secret-1"


def test_a_profile_without_a_display_name_is_named_by_its_id(auth, spotify, store):
    spotify.me = {"id": "demo-user", "display_name": None}
    assert auth.complete(_callback(_begin(auth, spotify))) == "demo-user"
    assert store.spotify_auth().display_name == "demo-user"


def _refused(auth: SpotifyAuth, paste: str) -> str:
    """Complete with `paste`, which must fail; the reason given."""
    with pytest.raises(SpotifyLoginError) as exc:
        auth.complete(paste)
    assert exc.value.reason == str(exc.value) and exc.value.reason.endswith(".")
    assert CODE not in exc.value.reason
    return exc.value.reason


@pytest.mark.parametrize(
    "paste",
    [
        lambda state: "",
        lambda state: "   ",
        lambda state: "not the address",
        lambda state: "AQ-code-is-19-chars",  # too short for a code: a typo, or the wrong text
        lambda state: "http://127.0.0.1:8888/callback",
        lambda state: f"http://127.0.0.1:8888/callback?state={state}",
        lambda state: f"http://127.0.0.1:8888/callback?code=&state={state}",
    ],
    ids=["empty", "blank", "words", "short", "no-query", "no-code", "empty-code"],
)
def test_a_malformed_paste_is_refused_and_the_sign_in_kept(auth, spotify, store, clock, paste):
    state = _begin(auth, spotify)
    assert _refused(auth, paste(state))
    assert spotify.requests == []
    assert store.spotify_auth() is None
    assert store.pending_states(now=clock.now) == [state]  # the right address still works
    assert auth.complete(_callback(state)) == "Demo User"


def test_an_address_from_another_sign_in_is_refused(auth, spotify, store, clock):
    state = _begin(auth, spotify)
    assert "Connect" in _refused(auth, _callback("state-of-another-sign-in"))
    assert spotify.requests == []
    assert store.spotify_auth() is None
    assert store.pending_states(now=clock.now) == [state]


def test_only_the_newest_ten_sign_ins_can_be_completed(auth, spotify, store, clock):
    states = []
    for _ in range(12):
        states.append(_begin(auth, spotify))
        clock.now += 1
    assert store.pending_states(now=clock.now) == states[:1:-1]
    assert "Connect" in _refused(auth, _callback(states[1]))
    assert auth.complete(_callback(states[-1])) == "Demo User"


def test_an_address_older_than_ten_minutes_is_refused(auth, spotify, store, clock):
    state = _begin(auth, spotify)
    clock.now += 601
    assert "10 minutes" in _refused(auth, _callback(state))
    assert spotify.requests == []
    assert store.spotify_auth() is None


def test_declining_in_spotify_is_reported_and_ends_that_sign_in(auth, spotify, store, clock):
    state = _begin(auth, spotify)
    reason = _refused(auth, f"http://127.0.0.1:8888/callback?error=access_denied&state={state}")
    assert "declined" in reason
    assert spotify.requests == []
    assert store.spotify_auth() is None
    assert store.pending_states(now=clock.now) == []


def test_another_spotify_error_is_named(auth, spotify, store):
    state = _begin(auth, spotify)
    reason = _refused(auth, f"127.0.0.1:8888/callback?error=server_error&state={state}")
    assert "server_error" in reason
    assert store.spotify_auth() is None


def test_an_odd_spotify_error_is_not_echoed(auth, spotify):
    state = _begin(auth, spotify)
    reason = _refused(auth, f"127.0.0.1:8888/callback?error=%3Cb%3Ehi%3C/b%3E&state={state}")
    assert "<b>" not in reason


def test_a_bare_code_needs_exactly_one_sign_in_in_progress(auth, spotify, store, clock):
    assert "Connect" in _refused(auth, CODE)  # none
    _begin(auth, spotify)
    _begin(auth, spotify)
    assert "whole address" in _refused(auth, CODE)  # two: which one is it for?
    assert spotify.requests == []
    assert store.spotify_auth() is None
    assert len(store.pending_states(now=clock.now)) == 2


def test_a_bare_code_ignores_an_expired_sign_in(auth, spotify, store, clock):
    _begin(auth, spotify)
    clock.now += 601
    _refused(auth, CODE)
    assert spotify.requests == []


def test_a_code_spotify_refuses_is_reported_and_nothing_stored(auth, spotify, store):
    state = _begin(auth, spotify)
    reason = _refused(auth, _callback(state, code="AQ-code-secret-wrong"))
    assert "AQ-code-secret-wrong" not in reason
    assert store.spotify_auth() is None


def test_spotify_unreachable_while_signing_in(auth, spotify, store):
    state = _begin(auth, spotify)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Temporary failure in name resolution", request=request)

    spotify.fail = unreachable
    assert "reach Spotify" in _refused(auth, _callback(state))
    assert store.spotify_auth() is None


def test_an_account_the_app_does_not_allow_is_explained(auth, spotify, store):
    spotify.me_status = 403  # Development Mode: the account isn't on the app's user list
    assert "User Management" in _refused(auth, _callback(_begin(auth, spotify)))
    assert store.spotify_auth() is None


def test_a_token_reply_without_tokens_is_refused(auth, spotify, store):
    state = _begin(auth, spotify)
    spotify.fail = lambda request: httpx.Response(200, json={"token_type": "Bearer"})
    _refused(auth, _callback(state))
    assert store.spotify_auth() is None


def test_a_failed_reconnect_keeps_the_sign_in_there_was(connected, spotify, store):
    before = store.spotify_auth()
    _refused(connected, _callback("state-of-another-sign-in"))
    assert store.spotify_auth() == before


# -- access tokens -------------------------------------------------------------------------------


def test_access_token_is_the_stored_one_while_a_minute_is_left(connected, spotify, clock):
    clock.now = START + 3600 - 60
    assert connected.access_token() == "access-secret-1"
    assert spotify.requests == []


def test_access_token_refreshes_with_less_than_a_minute_left(connected, spotify, store, clock):
    clock.now = START + 3600 - 59
    assert connected.access_token() == "access-secret-2"
    (form,) = spotify.forms("refresh_token")
    assert form == {
        "grant_type": "refresh_token",
        "refresh_token": "refresh-secret-1",
        "client_id": CLIENT_ID,
    }
    row = store.spotify_auth()
    assert row.refresh_token == "refresh-secret-2"  # the rotated one, saved
    assert row.access_expires_at == clock.now + 3600
    assert (row.authorised_at, row.display_name) == (START, "Demo User")  # not extended
    assert connected.access_token() == "access-secret-2"
    assert len(spotify.requests) == 1


def test_a_refresh_without_a_new_refresh_token_keeps_the_old_one(connected, spotify, store, clock):
    spotify.rotate = False
    clock.now = START + 3600
    assert connected.access_token() == "access-secret-2"
    assert store.spotify_auth().refresh_token == "refresh-secret-1"
    clock.now += 3600
    assert connected.access_token() == "access-secret-3"


def test_a_refused_refresh_signs_out(connected, spotify, store, clock):
    spotify.refresh_token = "revoked"  # e.g. access removed in the Spotify account, or 6 months on
    clock.now = START + 3600
    with pytest.raises(SpotifyNotConnected):
        connected.access_token()
    assert store.spotify_auth() is None
    assert connected.status()["connected"] is False


@pytest.mark.parametrize("status", [429, 500, 503])
def test_spotify_busy_while_refreshing_keeps_the_sign_in(connected, spotify, store, clock, status):
    before = store.spotify_auth()
    spotify.fail = lambda request: httpx.Response(status)
    clock.now = START + 3600
    with pytest.raises(SpotifyBusy):
        connected.access_token()
    assert store.spotify_auth() == before


def test_spotify_unreachable_while_refreshing_keeps_the_sign_in(connected, spotify, store, clock):
    before = store.spotify_auth()

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    spotify.fail = unreachable
    clock.now = START + 3600
    with pytest.raises(SpotifyBusy):
        connected.access_token()
    assert store.spotify_auth() == before


def test_callers_at_the_same_time_share_one_refresh(connected, spotify, clock):
    spotify.delay = 0.05  # long enough for every caller to arrive during the refresh
    clock.now = START + 3600
    with ThreadPoolExecutor(max_workers=4) as pool:
        tokens = list(pool.map(lambda _: connected.access_token(), range(4)))
    assert tokens == ["access-secret-2"] * 4
    assert len(spotify.forms("refresh_token")) == 1


def test_access_token_before_signing_in(auth, spotify):
    with pytest.raises(SpotifyNotConnected):
        auth.access_token()
    with pytest.raises(SpotifyNotConnected):
        auth.access_token(rejected="access-secret-1")
    assert spotify.requests == []


def test_a_rejected_access_token_is_refreshed_at_once(connected, spotify, store, clock):
    clock.now = START + 10  # nearly an hour left, but Spotify answered 401 to it
    assert connected.access_token(rejected="access-secret-1") == "access-secret-2"
    (form,) = spotify.forms("refresh_token")
    assert form["refresh_token"] == "refresh-secret-1"
    assert store.spotify_auth().refresh_token == "refresh-secret-2"
    assert connected.access_token() == "access-secret-2"  # the new one is kept
    assert len(spotify.requests) == 1


def test_a_rejected_token_already_replaced_is_not_refreshed_again(connected, spotify, clock):
    clock.now = START + 10
    connected.access_token(rejected="access-secret-1")
    spotify.requests.clear()
    # A caller who was given the old token before the refresh, and got its 401 late.
    assert connected.access_token(rejected="access-secret-1") == "access-secret-2"
    assert spotify.requests == []


def test_callers_rejected_at_the_same_time_share_one_refresh(connected, spotify, clock):
    spotify.delay = 0.05  # long enough for every caller to arrive during the refresh
    clock.now = START + 10
    with ThreadPoolExecutor(max_workers=4) as pool:
        tokens = list(
            pool.map(lambda _: connected.access_token(rejected="access-secret-1"), range(4))
        )
    assert tokens == ["access-secret-2"] * 4
    assert len(spotify.forms("refresh_token")) == 1


def test_a_refused_forced_refresh_signs_out(connected, spotify, store, clock):
    spotify.refresh_token = "revoked"
    clock.now = START + 10
    with pytest.raises(SpotifyNotConnected):
        connected.access_token(rejected="access-secret-1")
    assert store.spotify_auth() is None


# -- status and logout ---------------------------------------------------------------------------


def test_status_before_signing_in(auth):
    assert auth.status() == {
        "configured": True,
        "connected": False,
        "display_name": None,
        "expires_on": None,
    }


def test_status_when_signed_in_shows_when_to_sign_in_again(connected):
    # Spotify's refresh tokens last 6 months from the sign-in: 182 days on from 2026-12-07.
    assert connected.status() == {
        "configured": True,
        "connected": True,
        "display_name": "Demo User",
        "expires_on": "2027-06-07",
    }


def test_logout_forgets_the_sign_in(connected, store):
    connected.logout()
    assert store.spotify_auth() is None
    assert connected.status()["connected"] is False
    with pytest.raises(SpotifyNotConnected):
        connected.access_token()


# -- without a Client ID -------------------------------------------------------------------------


def test_without_a_client_id_spotify_is_not_configured(store, http, spotify, clock):
    auth = SpotifyAuth(store, "", http, clock=clock)
    for call in (auth.begin, lambda: auth.complete(CODE), auth.access_token):
        with pytest.raises(SpotifyNotConfigured):
            call()
    auth.logout()  # forgetting works regardless
    assert spotify.requests == []
    assert store.pending_states(now=clock.now) == []


def test_status_without_a_client_id_says_so(store, http, spotify, clock):
    store.save_spotify_auth(  # e.g. signed in before the Client ID was removed from .env
        SpotifyAuthRow("refresh-secret-1", "access-secret-1", START + 3600, START, "Demo User")
    )
    auth = SpotifyAuth(store, "", http, clock=clock)
    assert auth.status() == {
        "configured": False,
        "connected": False,
        "display_name": None,
        "expires_on": None,
    }
    assert spotify.requests == []


# -- secrets -------------------------------------------------------------------------------------


def test_no_code_verifier_or_token_is_ever_logged(auth, spotify, store, clock, caplog):
    caplog.set_level(logging.DEBUG)
    errors: list[Exception] = []

    def failing(call: Callable[[], object]) -> None:
        with pytest.raises(Exception) as exc:  # each kind is tested above
            call()
        errors.append(exc.value)

    auth.complete(_callback(_begin(auth, spotify)))  # signs in
    clock.now += 3600
    auth.access_token()  # refreshes
    spotify.fail = lambda request: httpx.Response(503)
    clock.now += 3600
    failing(auth.access_token)  # busy

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Temporary failure in name resolution", request=request)

    spotify.fail = unreachable
    failing(auth.access_token)  # busy, caused by the network error
    failing(lambda: auth.complete(_callback(_begin(auth, spotify))))  # unreachable, caused too
    spotify.fail = None
    spotify.refresh_token = "revoked"
    failing(auth.access_token)  # refused: signed out
    failing(lambda: auth.complete(_callback("state-of-another-sign-in")))
    failing(lambda: auth.complete(_callback(_begin(auth, spotify), code="AQ-code-secret-2")))
    spotify.me_status = 403
    failing(lambda: auth.complete(_callback(_begin(auth, spotify))))

    assert "HTTP Request" in caplog.text  # httpx's own lines were captured too
    secrets = [CODE, "AQ-code-secret-2", *spotify.verifiers, "access-secret", "refresh-secret"]
    assert len(spotify.verifiers) == 4
    for secret in secrets:
        assert secret not in caplog.text
        for error in errors:
            for told in (error, error.__cause__):  # an error's cause is shown with it in a log
                assert secret not in str(told) and secret not in repr(told)
    assert sum(error.__cause__ is not None for error in errors) == 2


def test_http_client_has_a_ten_second_timeout():
    with http_client() as client:
        assert client.timeout == httpx.Timeout(10.0)
