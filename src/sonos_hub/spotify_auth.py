"""Signing in to Spotify: Authorization Code with PKCE, finished with a pasted address.

Spotify sends the browser back to REDIRECT_URI, a loopback address where nothing answers, so the
browser shows an error page. The user pastes that page's address (or just the code in it) into
the hub, which holds the sign-in's verifier and swaps the code for tokens. No client secret, no
certificate, and it works from any device. Codes, verifiers and tokens are secrets: they are
never logged and never in an error message.
"""

import base64
import hashlib
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, runtime_checkable
from urllib.parse import parse_qs, quote, urlencode

import httpx

from sonos_hub.spotify_errors import (
    SpotifyBusy,
    SpotifyLoginError,
    SpotifyNotConfigured,
    SpotifyNotConnected,
)
from sonos_hub.store import SpotifyAuthRow, Store

_LOG = logging.getLogger(__name__)

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
ME_URL = "https://api.spotify.com/v1/me"
REDIRECT_URI = "http://127.0.0.1:8888/callback"  # as registered in the Spotify app, exactly
SCOPES = (
    "user-read-recently-played playlist-read-private playlist-read-collaborative user-library-read"
)
HTTP_TIMEOUT_S = 10.0
REFRESH_MARGIN_S = 60  # an access token with less than this left is refreshed before use
SIGN_IN_LASTS = timedelta(days=182)  # a refresh token lasts 6 months from the sign-in

# A code pasted alone: URL-safe characters only, and at least 20 of them (Spotify's are hundreds
# long), so a short slip of text is taken for what it is, not sent to Spotify as a code.
_CODE = re.compile(r"[A-Za-z0-9._~-]{20,}")
_ERROR_CODE = re.compile(r"[a-z_]{1,40}")  # an OAuth error code, safe to show and log

_EMPTY = "Paste the address from your browser's address bar."
_NOT_THE_ADDRESS = (
    "That isn't the address Spotify sent you to. After approving, copy the whole address from"
    " your browser's address bar and paste it here."
)
_NO_CODE = (
    "That address has no sign-in code in it. After approving in Spotify, copy the whole address"
    " from your browser's address bar and paste it here."
)
_STALE = (
    "That address is from an earlier sign-in, or more than 10 minutes old."
    " Choose Connect to start again."
)
_WHICH = "More than one sign-in is in progress: paste the whole address, not just the code."
_DECLINED = "You declined access in Spotify. Choose Connect to try again."
_STOPPED = "Spotify stopped the sign-in{}. Choose Connect to try again."
_REFUSED = "Spotify didn't accept that sign-in. Choose Connect to try again."
_UNREACHABLE = (
    "Couldn't reach Spotify. Check the hub's internet connection, then choose Connect to try again."
)
_BUSY = "Spotify couldn't finish the sign-in just now. Choose Connect to try again in a minute."
_UNREADABLE = "Spotify's reply couldn't be read. Choose Connect to try again."
_NOT_ALLOWED = (
    "Spotify refused this account: add it under User Management in your Spotify developer app,"
    " then choose Connect again."
)
_NO_PROFILE = "Couldn't read your Spotify profile. Choose Connect to try again."


def http_client() -> httpx.Client:
    """The client for calls to Spotify in production."""
    return httpx.Client(timeout=HTTP_TIMEOUT_S)


@runtime_checkable
class SpotifySignIn(Protocol):
    """What the API uses of a Spotify sign-in: SpotifyAuth, or FAKE mode's FakeSpotifyAuth."""

    def begin(self) -> str: ...

    def complete(self, pasted: str) -> str: ...

    def status(self) -> dict[str, Any]: ...

    def logout(self) -> None: ...


class SpotifyAuth:
    """The owner's Spotify sign-in, kept in the store.

    Without a Client ID, begin(), complete() and access_token() raise SpotifyNotConfigured;
    status() says so instead, and logout() works regardless. begin() starts a sign-in and
    complete() finishes it, raising SpotifyLoginError with a reason for the user. access_token()
    raises SpotifyNotConnected when no one is signed in or Spotify has ended the sign-in, and
    SpotifyBusy when Spotify can't refresh it just now.
    """

    def __init__(
        self,
        store: Store,
        client_id: str,
        http: httpx.Client,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._client_id = client_id
        self._http = http
        self._clock = clock
        # Held while the stored sign-in is read and changed: callers who find the access token
        # stale wait for one refresh, rather than each spending the (rotating) refresh token.
        self._lock = threading.Lock()

    def begin(self) -> str:
        """The address of Spotify's consent page for a new sign-in, valid for 10 minutes, or
        until 10 newer sign-ins have begun."""
        self._configured()
        verifier = secrets.token_urlsafe(64)  # 86 characters: PKCE takes 43 to 128
        state = secrets.token_urlsafe(16)
        self._store.add_pending(state, verifier, now=self._clock())
        query = {
            "client_id": self._client_id,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPES,
            "code_challenge_method": "S256",
            "code_challenge": _challenge(verifier),
            "state": state,
        }
        return f"{AUTHORIZE_URL}?{urlencode(query, quote_via=quote)}"

    def complete(self, pasted: str) -> str:
        """Finish a sign-in from the address Spotify sent the browser to; the account's name.

        `pasted` is that address, with or without its scheme, or the code alone when exactly one
        sign-in is in progress. A sign-in that fails stores nothing, and one that got as far as
        Spotify is used up.
        """
        self._configured()
        started = self._clock()
        params = _callback_params(pasted)
        state = params.get("state")
        if "error" in params:
            if state:
                self._store.take_pending(state, now=started)  # that sign-in is over
            raise SpotifyLoginError(_spotify_error(params["error"]))
        code = params.get("code")
        if not code:
            raise SpotifyLoginError(_NO_CODE)
        if state is None:
            states = self._store.pending_states(now=started)
            if len(states) > 1:
                raise SpotifyLoginError(_WHICH)
            if not states:
                raise SpotifyLoginError(_STALE)
            state = states[0]
        verifier = self._store.take_pending(state, now=started)
        if verifier is None:
            raise SpotifyLoginError(_STALE)

        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": self._client_id,
            "code_verifier": verifier,
        }
        reply = self._login_call("POST", TOKEN_URL, data=form)
        if reply.status_code in (400, 401):
            _LOG.warning("Spotify refused a sign-in code (%s)", _error_code(reply))
            raise SpotifyLoginError(_REFUSED)
        if reply.status_code != 200:
            _LOG.warning("Spotify's token service answered %d to a sign-in", reply.status_code)
            raise SpotifyLoginError(_BUSY)
        tokens = _tokens(reply)
        if tokens is None or tokens[1] is None:
            raise SpotifyLoginError(_UNREADABLE)
        access, refresh, expires_in = tokens

        name = self._display_name(access)
        with self._lock:
            self._store.save_spotify_auth(
                SpotifyAuthRow(
                    refresh_token=refresh,
                    access_token=access,
                    access_expires_at=started + expires_in,
                    authorised_at=started,
                    display_name=name,
                )
            )
        _LOG.info("Signed in to Spotify")
        return name

    def access_token(self, rejected: str | None = None) -> str:
        """A current access token, refreshed first when less than a minute is left on it.

        `rejected` is a token Spotify just answered 401 to: if it is still the stored one, it is
        refreshed now. If another caller has replaced it meanwhile, that replacement is the
        answer, so callers rejected together spend the (rotating) refresh token once.
        """
        self._configured()
        with self._lock:
            auth = self._store.spotify_auth()
            if auth is None:
                raise SpotifyNotConnected
            now = self._clock()
            if auth.access_token != rejected and auth.access_expires_at - now >= REFRESH_MARGIN_S:
                return auth.access_token
            return self._refresh(auth, now)

    def status(self) -> dict[str, Any]:
        """Whether Spotify is set up (a Client ID), whether someone is signed in, as whom, and
        the day the sign-in ends (ISO, UTC). It never raises SpotifyNotConfigured."""
        auth = self._store.spotify_auth() if self._client_id else None
        if auth is None:
            return {
                "configured": bool(self._client_id),
                "connected": False,
                "display_name": None,
                "expires_on": None,
            }
        ends = datetime.fromtimestamp(auth.authorised_at, UTC) + SIGN_IN_LASTS
        return {
            "configured": True,
            "connected": True,
            "display_name": auth.display_name,
            "expires_on": ends.date().isoformat(),
        }

    def logout(self) -> None:
        """Forget the sign-in. (Spotify has no way to revoke a token: the account page does.)"""
        with self._lock:
            self._store.clear_spotify_auth()

    # -- internals ---------------------------------------------------------

    def _configured(self) -> None:
        if not self._client_id:
            raise SpotifyNotConfigured

    def _login_call(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            return self._http.request(method, url, **kwargs)
        except httpx.HTTPError as e:
            _LOG.warning("Couldn't reach Spotify to sign in: %s", type(e).__name__)
            raise SpotifyLoginError(_UNREACHABLE) from e

    def _display_name(self, access_token: str) -> str:
        """The signed-in account's display name, or its id when it has none."""
        reply = self._login_call("GET", ME_URL, headers={"Authorization": f"Bearer {access_token}"})
        if reply.status_code == 403:  # Development Mode: not on the app's list of users
            raise SpotifyLoginError(_NOT_ALLOWED)
        if reply.status_code != 200:
            _LOG.warning("Spotify answered %d for the profile", reply.status_code)
            raise SpotifyLoginError(_NO_PROFILE)
        try:
            profile = reply.json()
            name = profile.get("display_name") or profile["id"]
        except (ValueError, KeyError, AttributeError):
            raise SpotifyLoginError(_NO_PROFILE) from None
        if not isinstance(name, str):
            raise SpotifyLoginError(_NO_PROFILE)
        return name

    def _refresh(self, auth: SpotifyAuthRow, now: float) -> str:
        """Refresh `auth`'s access token and save it, with the rotated refresh token if any.

        Spotify refusing the refresh token ends the sign-in. Called with the lock held.
        """
        form = {
            "grant_type": "refresh_token",
            "refresh_token": auth.refresh_token,
            "client_id": self._client_id,
        }
        try:
            reply = self._http.post(TOKEN_URL, data=form)
        except httpx.HTTPError as e:
            _LOG.warning("Couldn't reach Spotify to refresh the sign-in: %s", type(e).__name__)
            raise SpotifyBusy from e
        if reply.status_code in (400, 401):  # invalid_grant: revoked, or 6 months old
            _LOG.warning("Spotify ended the sign-in (%s): connect again", _error_code(reply))
            self._store.clear_spotify_auth()
            raise SpotifyNotConnected
        if reply.status_code != 200:
            _LOG.warning("Spotify's token service answered %d to a refresh", reply.status_code)
            raise SpotifyBusy
        tokens = _tokens(reply)
        if tokens is None:
            _LOG.warning("Spotify's reply to a refresh couldn't be read")
            raise SpotifyBusy
        access, refresh, expires_in = tokens
        refreshed = replace(
            auth,
            access_token=access,
            access_expires_at=now + expires_in,
            refresh_token=refresh or auth.refresh_token,  # Spotify may or may not rotate it
        )
        self._store.save_spotify_auth(refreshed)
        _LOG.debug("Refreshed the Spotify access token")
        return access


def _challenge(verifier: str) -> str:
    """PKCE's S256 code challenge: the verifier's SHA-256, base64url without padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _callback_params(pasted: str) -> dict[str, str]:
    """code, state and error, those there are, from a pasted callback address or a lone code."""
    text = pasted.strip()
    if not text:
        raise SpotifyLoginError(_EMPTY)
    if "?" not in text and "=" not in text:
        if not _CODE.fullmatch(text):
            raise SpotifyLoginError(_NOT_THE_ADDRESS)
        return {"code": text}
    query = text.split("?", 1)[-1].split("#", 1)[0]
    return {
        key: values[0]
        for key, values in parse_qs(query).items()
        if key in ("code", "state", "error")
    }


def _spotify_error(error: str) -> str:
    """The reason for an error Spotify sent back instead of a code."""
    if error == "access_denied":
        return _DECLINED
    return _STOPPED.format(f" ({error})" if _ERROR_CODE.fullmatch(error) else "")


def _error_code(reply: httpx.Response) -> str:
    """The OAuth error code in a token service reply, for the log."""
    try:
        error = reply.json().get("error")
    except (ValueError, AttributeError):
        return f"HTTP {reply.status_code}"
    if isinstance(error, str) and _ERROR_CODE.fullmatch(error):
        return error
    return f"HTTP {reply.status_code}"


def _tokens(reply: httpx.Response) -> tuple[str, str | None, float] | None:
    """(access token, refresh token if any, seconds the access token lasts) from a token reply;
    None if it isn't one."""
    try:
        body = reply.json()
        access = body["access_token"]
        refresh = body.get("refresh_token")
        expires_in = float(body.get("expires_in", 3600))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(access, str) or not access or not isinstance(refresh, str | None):
        return None
    return access, refresh or None, expires_in
