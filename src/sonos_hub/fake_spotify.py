"""Spotify for SONOS_HUB_FAKE=1: a placeholder sign-in and library in memory, no network.

The hub starts signed in as "Demo User". Connect gives the address Spotify would send the
browser back to, and any paste of 20 characters or more signs in again, so the Settings card,
the picker and their end-to-end tests work offline. Every name here is a placeholder, and the
sign-in day is fixed, so the README's screenshots come out the same on any day.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from sonos_hub.model import RecentPlay, SpotifyItem
from sonos_hub.spotify_auth import REDIRECT_URI, SIGN_IN_LASTS
from sonos_hub.spotify_errors import SpotifyLoginError, SpotifyNotConnected
from sonos_hub.spotify_library import LIKED_SONGS, PAGE, SEARCH_LIMIT, Page

DISPLAY_NAME = "Demo User"
MIN_PASTE = 20  # characters a paste needs, as a bare code does for the real sign-in
LIKED_COUNT = 75  # two pages: enough to try "Load more" and the Liked Songs queueing
SIGNED_IN_ON = date(2026, 12, 1)  # every sign-in's day: "reconnect by June 1, 2027"
_NOT_THE_ADDRESS = (
    "That isn't the address Spotify sent you to. The demo hub takes any paste of 20 characters"
    " or more."
)


def _uri(kind: str, slug: str, n: int) -> str:
    """A placeholder Spotify URI with a 22-character id, as Spotify's are."""
    return f"spotify:{kind}:{slug}{n:0{22 - len(slug)}d}"


_PLAYLISTS = [
    SpotifyItem(_uri("playlist", "examplemix", n), "playlist", title, DISPLAY_NAME, None)
    for n, title in enumerate(
        ["Example Mix", "Morning Demo", "Road Trip Example", "Focus Placeholder", "Party Demo"], 1
    )
]
_ALBUMS = [
    SpotifyItem(_uri("album", "demoalbum", n), "album", title, artist, None)
    for n, (title, artist) in enumerate(
        [
            ("Demo Album", "Demo Artist"),
            ("Placeholder Sessions", "Example Band"),
            ("Sample Season", "Demo Artist"),
            ("Example Live", "Example Band"),
        ],
        1,
    )
]
_ARTISTS = ["Demo Artist", "Example Band", "Placeholder Trio"]
_LIKED = [
    SpotifyItem(_uri("track", "demotrack", n), "track", f"Demo Song {n}", _ARTISTS[n % 3], None)
    for n in range(1, LIKED_COUNT + 1)
]
# Recently played, an hour apart, the last on the evening of the sign-in day: before anything the
# hub plays, which Recent lists first.
_LAST_PLAYED = datetime(2026, 12, 1, 20, 0, tzinfo=UTC).timestamp()
_RECENT = [
    RecentPlay(_LAST_PLAYED - 3600 * n, item)
    for n, item in enumerate(
        [_PLAYLISTS[0], LIKED_SONGS, _ALBUMS[0], _PLAYLISTS[3], _LIKED[2], _LIKED[6]]
    )
]


class FakeSpotifyAuth:
    """The sign-in, as far as the API uses SpotifyAuth, in memory: signed in from the start."""

    def __init__(self, today: Callable[[], date] = lambda: SIGNED_IN_ON) -> None:
        self._today = today
        self._since: date | None = today()  # the day of the sign-in; None when signed out

    def begin(self) -> str:
        """Where Spotify would send the browser after approving: paste it to sign in."""
        return f"{REDIRECT_URI}?code=demo-code-placeholder-0001&state=demo"

    def complete(self, pasted: str) -> str:
        if len(pasted.strip()) < MIN_PASTE:
            raise SpotifyLoginError(_NOT_THE_ADDRESS)
        self._since = self._today()
        return DISPLAY_NAME

    def status(self) -> dict[str, Any]:
        since = self._since
        return {
            "configured": True,
            "connected": since is not None,
            "display_name": DISPLAY_NAME if since else None,
            "expires_on": (since + SIGN_IN_LASTS).isoformat() if since else None,
        }

    def logout(self) -> None:
        self._since = None

    def check(self) -> None:
        """SpotifyNotConnected when signed out, as the real library finds out from Spotify."""
        if self._since is None:
            raise SpotifyNotConnected


class FakeSpotifyLibrary:
    """SpotifyLibrary's calls answered from the placeholder library above (no art)."""

    def __init__(self, auth: FakeSpotifyAuth) -> None:
        self._auth = auth

    def recent(self, limit: int = 50) -> list[RecentPlay]:
        self._auth.check()
        return _RECENT[:limit]

    def playlists(self, offset: int = 0) -> Page:
        return self._page(_PLAYLISTS, offset)

    def albums(self, offset: int = 0) -> Page:
        return self._page(_ALBUMS, offset)

    def liked(self, offset: int = 0) -> Page:
        return self._page(_LIKED, offset)

    def liked_uris(self, max: int = 100) -> list[str]:
        self._auth.check()
        return [t.uri for t in _LIKED[:max]]

    def search(self, q: str) -> dict[str, list[SpotifyItem]]:
        """The first 10 of each kind whose title or subtitle holds `q`, ignoring case."""
        self._auth.check()
        needle = q.casefold()

        def found(items: list[SpotifyItem]) -> list[SpotifyItem]:
            hits = [i for i in items if needle in f"{i.title}\n{i.subtitle or ''}".casefold()]
            return hits[:SEARCH_LIMIT]

        return {"tracks": found(_LIKED), "albums": found(_ALBUMS), "playlists": found(_PLAYLISTS)}

    @staticmethod
    def titles() -> dict[str, str]:
        """Every placeholder URI's title, for FakeGateway.spotify_titles."""
        return {i.uri: i.title for i in (*_PLAYLISTS, *_ALBUMS, *_LIKED)}

    def _page(self, items: list[SpotifyItem], offset: int) -> Page:
        self._auth.check()
        more = offset + PAGE < len(items)
        return {
            "items": items[offset : offset + PAGE],
            "next_offset": offset + PAGE if more else None,
        }
