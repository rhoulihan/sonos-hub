"""The owner's Spotify library and Spotify's catalogue, read through the Web API for the picker.

Only what an app in Development Mode may read: recently played, the owner's playlists, saved
albums and liked songs, a search of at most 10 of each kind, and a playlist's or album's name and
art. Never a playlist's tracks: Development Mode refuses them for playlists the owner doesn't own,
and the speakers don't need them, as they expand a playlist or album from its URI. A playlist
Spotify made (an editorial playlist, a radio, a mix) is a 404 to such an app: Spotify's public
oEmbed, asked without the sign-in, names it instead.

Every call refreshes a refused (401) access token once, and waits out one rate limit (429) whose
Retry-After is 5 s or less. A token refused again raises SpotifyNotConnected. A second rate
limit, one longer than 5 s or without a Retry-After (not waited: asking again sooner than told
would only be refused again), a failure (5xx) or no connection raises SpotifyBusy. A 403 (the app
owner's Premium lapsed, the account not on the app's user list, a Development Mode limit) raises
SpotifyForbidden, and any other unexpected reply SpotifyError.
"""

import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, Protocol, TypedDict, runtime_checkable

import httpx

from sonos_hub.model import RecentPlay, SpotifyItem, SpotifyKind
from sonos_hub.spotify_auth import SpotifyAuth
from sonos_hub.spotify_errors import (
    SpotifyBusy,
    SpotifyError,
    SpotifyForbidden,
    SpotifyNotConnected,
)

_LOG = logging.getLogger(__name__)

API_URL = "https://api.spotify.com/v1"
OEMBED_URL = "https://open.spotify.com/oembed"
PAGE = 50  # items per page of a library list: Spotify's most
RECENT_MAX = 50  # plays Spotify lists at most
SEARCH_LIMIT = 10  # results of each kind: Development Mode's most
ART_MAX_PX = 640
LOOKUP_TTL_S = 3600  # a playlist's or album's name and art are kept this long
RETRY_AFTER_MAX_S = 5.0  # the longest rate limit waited out
PLAYLIST_FIELDS = "name,images,owner(display_name)"  # all recent() needs: not the tracks
LIKED_SONGS = SpotifyItem("liked", "liked", "Liked Songs", None, None)

# A playlist or album context, by the URI recently played gives it (some playlists still have
# the older spotify:user:<id>:playlist:<id> form).
_CONTEXT = re.compile(r"spotify:(?:user:[^:]+:)?(playlist|album):([A-Za-z0-9]+)")


class Page(TypedDict):
    """A page of a library list, and the offset of the next page (None after the last)."""

    items: list[SpotifyItem]
    next_offset: int | None


@runtime_checkable
class SpotifyReader(Protocol):
    """What the API uses of a Spotify library: SpotifyLibrary, or FAKE mode's
    FakeSpotifyLibrary."""

    def recent(self, limit: int = RECENT_MAX) -> list[RecentPlay]: ...

    def playlists(self, offset: int = 0) -> Page: ...

    def albums(self, offset: int = 0) -> Page: ...

    def liked(self, offset: int = 0) -> Page: ...

    def liked_uris(self, max: int = 100) -> list[str]: ...

    def search(self, q: str) -> dict[str, list[SpotifyItem]]: ...


class _OembedNotNow(Exception):
    """oEmbed couldn't answer just now: the playlist is left out of Recent, and not kept."""


class _OembedReach:
    """Within one recent(): whether open.spotify.com is still worth asking."""

    def __init__(self) -> None:
        self.reachable = True


class SpotifyLibrary:
    """Read-only calls to the Web API as the signed-in owner.

    Calls block, for up to 10 s a request plus a rate limit's wait: run them off the event loop.
    """

    def __init__(
        self,
        auth: SpotifyAuth,
        http: httpx.Client,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._auth = auth
        self._http = http
        self._clock = clock
        self._sleep = sleep
        # Context URI -> (when read, the item, or None if Spotify won't describe it). Calls come
        # from several threads: the lock is held to read or change it, never over a request.
        self._contexts: dict[str, tuple[float, SpotifyItem | None]] = {}
        self._contexts_lock = threading.Lock()

    def recent(self, limit: int = RECENT_MAX) -> list[RecentPlay]:
        """When each playlist and album (and Liked Songs) of the last `limit` plays, and each
        track played outside any of them, was last played: each once, the latest played first.
        A play whose time can't be read is skipped.

        An artist context is left out (the speakers can't play an artist by URI), and so is a
        playlist or album Spotify won't describe (private, deleted, not for Development Mode;
        for a playlist, unless oEmbed names it) or answers oddly about. Spotify busy, refusing
        the hub or the sign-in fails it all.
        """
        body = self._get("/me/player/recently-played", {"limit": min(limit, RECENT_MAX)})
        self._forget_old_contexts()
        contexts: dict[str, SpotifyItem | None] = {}
        plays: list[RecentPlay] = []
        oembed = _OembedReach()
        for play in _items(body):
            played_at = _played_at(play.get("played_at"))
            if played_at is None:
                continue
            context = play.get("context")
            uri = context.get("uri") if isinstance(context, dict) else None
            if isinstance(uri, str):
                if uri not in contexts:
                    contexts[uri] = self._context(context.get("type"), uri, oembed)
                item = contexts[uri]
            else:
                item = _track(play.get("track"))
            if item is not None:
                plays.append(RecentPlay(played_at, item))
        return _newest(plays)  # one URI may come in two forms

    def playlists(self, offset: int = 0) -> Page:
        """The owner's playlists, their own and those they follow, as Spotify orders them."""
        return self._page("/me/playlists", offset, _playlist)

    def albums(self, offset: int = 0) -> Page:
        """The owner's saved albums, the latest saved first."""
        return self._page("/me/albums", offset, lambda saved: _album(saved.get("album")))

    def liked(self, offset: int = 0) -> Page:
        """The owner's liked songs, the latest liked first, without local files."""
        return self._page("/me/tracks", offset, lambda saved: _track(saved.get("track")))

    def liked_uris(self, max: int = 100) -> list[str]:
        """The URIs of the latest `max` liked songs, for playing Liked Songs, which has no URI of
        its own. Local files are left out, and so are songs Spotify says can't play in the
        owner's country: the speakers would refuse them one by one."""
        uris: list[str] = []
        for offset in range(0, max, PAGE):
            params = {"limit": min(PAGE, max - offset), "offset": offset, "market": "from_token"}
            body = self._get("/me/tracks", params)
            for saved in _items(body):
                track = _track(saved.get("track"))
                if track and saved["track"].get("is_playable") is not False:
                    uris.append(track.uri)
            if not body.get("next"):
                break
        return uris[:max]

    def search(self, q: str) -> dict[str, list[SpotifyItem]]:
        """Spotify's top 10 tracks, albums and playlists for `q`."""
        body = self._get("/search", {"q": q, "type": "track,album,playlist", "limit": SEARCH_LIMIT})
        return {
            "tracks": [t for t in map(_track, _items(body.get("tracks"))) if t],
            "albums": [a for a in map(_album, _items(body.get("albums"))) if a],
            "playlists": [p for p in map(_playlist, _items(body.get("playlists"))) if p],
        }

    # -- internals ---------------------------------------------------------

    def _page(self, path: str, offset: int, item: Callable[[dict], SpotifyItem | None]) -> Page:
        body = self._get(path, {"limit": PAGE, "offset": offset})
        return {
            "items": [i for i in map(item, _items(body)) if i],
            "next_offset": offset + PAGE if body.get("next") else None,
        }

    def _context(self, kind: Any, uri: str, oembed: _OembedReach) -> SpotifyItem | None:
        """The item for a recently played context: Liked Songs, or a playlist or album with its
        name and art read from Spotify (and kept for an hour); None for anything else. A playlist
        Spotify won't describe is asked of oEmbed, while `oembed` is reachable."""
        if kind == "collection" and uri.endswith(":collection"):
            return LIKED_SONGS
        match = _CONTEXT.fullmatch(uri)
        if match is None or match[1] != kind:
            return None  # an artist, a podcast, …
        kind, id_ = match[1], match[2]
        key = f"spotify:{kind}:{id_}"
        now = self._clock()
        with self._contexts_lock:
            cached = self._contexts.get(key)
        if cached is not None and now - cached[0] < LOOKUP_TTL_S:
            return cached[1]
        try:
            if kind == "playlist":
                body = self._find("/playlists/{id}", id_, {"fields": PLAYLIST_FIELDS})
                item = _playlist(body, uri=key) or self._oembed(key, id_, oembed)
            else:
                item = _album(self._find("/albums/{id}", id_), uri=key)
        except SpotifyError as e:
            if type(e) is not SpotifyError:  # busy, refusing the hub, signed out: all fail
                raise
            return None  # an odd reply about this one (already logged): left out, not kept
        except _OembedNotNow:
            return None  # left out, not kept: oEmbed is asked again next time
        with self._contexts_lock:
            self._contexts[key] = (now, item)
        return item

    def _oembed(self, uri: str, id_: str, reach: _OembedReach) -> SpotifyItem | None:
        """Playlist `id_` (as `uri`) by its title and thumbnail from Spotify's public oEmbed,
        which is asked without the sign-in; no owner. Logged without the id, and never raised
        as a SpotifyError, since Recent lists the rest anyway:

        None when oEmbed says it can't name the playlist (404, or a reply with no title), which
        is kept like any answer; _OembedNotNow when it couldn't answer just now (no connection,
        a timeout, a rate limit, a failure, a reply that can't be read), which isn't. Once it
        can't be reached, `reach` says so and the rest of the call doesn't ask again: each try
        would wait out the whole timeout."""
        if not reach.reachable:
            raise _OembedNotNow
        page = f"https://open.spotify.com/playlist/{id_}"
        try:
            reply = self._http.get(OEMBED_URL, params={"url": page})
        except httpx.HTTPError as e:
            reach.reachable = False
            _LOG.warning("oembed playlist: couldn't reach Spotify: %s", type(e).__name__)
            raise _OembedNotNow from e
        if reply.status_code != 200:
            _LOG.warning("oembed playlist: Spotify answered %d", reply.status_code)
            if reply.status_code == 404:
                return None
            raise _OembedNotNow
        try:
            body = reply.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            _LOG.warning("oembed playlist: Spotify's reply couldn't be read")
            raise _OembedNotNow
        title = body.get("title")
        if not (isinstance(title, str) and title):
            _LOG.warning("oembed playlist: Spotify's reply has no title")
            return None
        art = body.get("thumbnail_url")
        https = isinstance(art, str) and art.startswith("https://")
        return SpotifyItem(uri, "playlist", title, None, art if https else None)

    def _forget_old_contexts(self) -> None:
        now = self._clock()
        with self._contexts_lock:
            self._contexts = {
                uri: kept for uri, kept in self._contexts.items() if now - kept[0] < LOOKUP_TTL_S
            }

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        """Spotify's JSON object for GET `path`."""
        return _body(self._call(path, params), path)

    def _find(
        self, template: str, id_: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """As _get for `template` with `id_` for its {id}, but None when Spotify won't show the
        thing (403) or has no such thing (404). It is logged by `template`: an id is private."""
        reply = self._call(template.format(id=id_), params, shown=template)
        return None if reply.status_code in (403, 404) else _body(reply, template)

    def _call(
        self, path: str, params: dict[str, Any] | None, shown: str | None = None
    ) -> httpx.Response:
        """Spotify's reply to GET `path`, after one refresh for a 401 and one wait for a 429.
        A failure is logged with `shown` for the path, if given."""
        token = self._auth.access_token()
        refreshed = waited = False
        while True:
            reply = self._send(path, params, token)
            status = reply.status_code
            if status == 401 and not refreshed:
                refreshed = True
                token = self._auth.access_token(rejected=token)
            elif status == 429 and not waited and (wait := _retry_after(reply)) is not None:
                waited = True
                _LOG.info("Spotify asked the hub to wait %g s", wait)
                self._sleep(wait)
            else:
                break
        if status == 401:
            _LOG.warning("Spotify refused a refreshed access token")
            raise SpotifyNotConnected
        if status == 429 or status >= 500:
            _LOG.warning("Spotify answered %d for %s", status, shown or path)
            raise SpotifyBusy(f"Spotify answered {status}")
        return reply

    def _send(self, path: str, params: dict[str, Any] | None, token: str) -> httpx.Response:
        try:
            return self._http.get(
                API_URL + path, params=params, headers={"Authorization": f"Bearer {token}"}
            )
        except httpx.HTTPError as e:
            _LOG.warning("Couldn't reach Spotify: %s", type(e).__name__)
            raise SpotifyBusy("Couldn't reach Spotify") from e


def merge_recent(
    spotify: list[RecentPlay], hub: list[RecentPlay], limit: int = RECENT_MAX
) -> list[SpotifyItem]:
    """The picker's Recent: what Spotify's history and the hub's own have played, each URI once
    as its latest play has it, the latest played first, `limit` at most."""
    return [play.item for play in _newest([*spotify, *hub])[:limit]]


def _newest(plays: Iterable[RecentPlay]) -> list[RecentPlay]:
    """Each URI's latest play of `plays` (the first given of a tie), the latest first."""
    latest: dict[str, RecentPlay] = {}
    for play in plays:
        kept = latest.get(play.item.uri)
        if kept is None or play.played_at > kept.played_at:
            latest[play.item.uri] = play
    return sorted(latest.values(), key=lambda play: play.played_at, reverse=True)


def _played_at(value: Any) -> float | None:
    """A play's time as recently played gives it (ISO 8601, 2026-12-05T01:09:56.005Z) in Unix
    seconds, UTC unless it says otherwise; None if it can't be read."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).timestamp()


def _retry_after(reply: httpx.Response) -> float | None:
    """The seconds a 429 says to wait, if it says and they are 5 or fewer; None means don't
    wait (a longer wait would hold the user up, and asking sooner would be refused again)."""
    try:
        wait = float(reply.headers["Retry-After"])
    except (KeyError, ValueError):
        return None
    return max(wait, 0.0) if wait <= RETRY_AFTER_MAX_S else None


def _body(reply: httpx.Response, path: str) -> dict[str, Any]:
    """A 200 reply's JSON object. SpotifyForbidden for a 403, SpotifyError for anything else,
    logged with `path` (a template, such as /playlists/{id}, for a lookup by id).

    (_call has already raised for a 401, 429 or 5xx.)
    """
    if reply.status_code != 200:
        _LOG.warning("Spotify answered %d for %s", reply.status_code, path)
        if reply.status_code == 403:
            raise SpotifyForbidden
        raise SpotifyError(f"Spotify answered {reply.status_code}")
    try:
        body = reply.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        _LOG.warning("Spotify's reply for %s couldn't be read", path)
        raise SpotifyError("Spotify's reply couldn't be read")
    return body


def _items(paging: Any) -> list[dict[str, Any]]:
    """A paging object's items, without the nulls Spotify sometimes lists."""
    items = paging.get("items") if isinstance(paging, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _item(
    obj: Any, kind: SpotifyKind, subtitle: str | None, uri: str | None = None
) -> SpotifyItem | None:
    """A SpotifyItem from a Spotify object of `kind`, or None if it has no name or no URI of
    that kind (a local file, an episode)."""
    uri = uri or obj.get("uri")
    name = obj.get("name")
    if not (isinstance(uri, str) and uri.startswith(f"spotify:{kind}:")):
        return None
    if not (isinstance(name, str) and name):
        return None
    pictured = obj.get("album") if kind == "track" else obj  # a track has its album's art
    images = pictured.get("images") if isinstance(pictured, dict) else None
    return SpotifyItem(uri, kind, name, subtitle, _art(images))


def _playlist(obj: Any, uri: str | None = None) -> SpotifyItem | None:
    if not isinstance(obj, dict):
        return None
    owner = obj.get("owner")
    name = owner.get("display_name") if isinstance(owner, dict) else None
    return _item(obj, "playlist", name if isinstance(name, str) and name else None, uri)


def _album(obj: Any, uri: str | None = None) -> SpotifyItem | None:
    if not isinstance(obj, dict):
        return None
    return _item(obj, "album", _artists(obj.get("artists")), uri)


def _track(obj: Any) -> SpotifyItem | None:
    if not isinstance(obj, dict) or obj.get("is_local"):
        return None
    return _item(obj, "track", _artists(obj.get("artists")))


def _artists(artists: Any) -> str | None:
    """The artists' names, joined."""
    if not isinstance(artists, list):
        return None
    names = [a["name"] for a in artists if isinstance(a, dict) and isinstance(a.get("name"), str)]
    return ", ".join(n for n in names if n) or None


def _art(images: Any) -> str | None:
    """The largest image at most 640 px across; failing that, the first of unknown size (a
    playlist's uploaded cover has none), then the smallest."""
    if not isinstance(images, list):
        return None
    sized: list[tuple[int, str]] = []
    unsized: list[str] = []
    for image in images:
        url = image.get("url") if isinstance(image, dict) else None
        if not (isinstance(url, str) and url):
            continue
        width, height = image.get("width"), image.get("height")
        if isinstance(width, int) and isinstance(height, int):
            sized.append((max(width, height), url))
        else:
            unsized.append(url)
    fitting = [s for s in sized if s[0] <= ART_MAX_PX]
    if fitting:
        return max(fitting, key=lambda s: s[0])[1]
    if unsized:
        return unsized[0]
    return min(sized, key=lambda s: s[0])[1] if sized else None
