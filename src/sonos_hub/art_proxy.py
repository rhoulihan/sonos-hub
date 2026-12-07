"""ArtProxy: cover art and station logos fetched for the display, so its canvas can read them.

A canvas may read the pixels of a same-origin image only, and the display dithers the art into
dots: GET /api/art fetches it through the hub. It fetches only from where the hub's own art comes
from, so it is no open proxy and no way into the LAN:

- a known speaker's art, `http://<speaker IP>:1400/getaa?...`;
- Spotify's image hosts, `https://i.scdn.co/...`, `*.scdn.co` and `*.spotifycdn.com`;
- the hosts of the hub's saved station logos, over http or https.

No redirect is followed, a fetch gives up after TIMEOUT_S, a reply over MAX_BYTES is dropped as
it streams in, and only an image passes: one typed image/*, or, untyped, one whose first bytes
are a JPEG's, PNG's, GIF's or WebP's (an S1 speaker's /getaa reply has no Content-Type). Logs
name a URL's host only: a speaker's art URL holds the track's URI.
"""

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from typing import NamedTuple

import httpx

_LOG = logging.getLogger(__name__)

TIMEOUT_S = 5  # for each of connecting, sending and every read, and for the fetch as a whole
MAX_BYTES = 2_000_000
CACHE_SIZE = 64  # images kept, the least recently used dropped first
CACHE_S = 600  # how long one is kept; also how long the browser may keep it
SPEAKER_PORT = 1400
_SPOTIFY_HOST = "i.scdn.co"
_SPOTIFY_DOMAINS = (".scdn.co", ".spotifycdn.com")
# Image formats by their first bytes, for a reply that names no type.
_SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


class ArtNotAllowed(Exception):
    """The URL is not one the hub fetches art from."""

    def __init__(self) -> None:
        super().__init__("not a source of art the hub knows")


class ArtUnavailable(Exception):
    """The art couldn't be fetched, or what came was no image within the limits."""

    def __init__(self) -> None:
        super().__init__("the art couldn't be fetched")


class _Art(NamedTuple):
    body: bytes
    content_type: str
    fetched_at: float


def http_client() -> httpx.Client:
    """The client for fetching art in production."""
    return httpx.Client(timeout=TIMEOUT_S, follow_redirects=False)


def offline_client() -> httpx.Client:
    """FAKE mode's: it never reaches the network, so every fetch is unavailable."""

    def no_network(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("FAKE mode has no network", request=request)

    return httpx.Client(transport=httpx.MockTransport(no_network))


def station_hosts(logo_urls: Iterable[str | None]) -> set[str]:
    """ArtProxy's `station_hosts` from the saved stations' logo URLs: each one's host, with
    ":port" when its port is not its scheme's own."""
    hosts = set()
    for url in logo_urls:
        try:
            parsed = httpx.URL(url or "")
        except httpx.InvalidURL:
            continue
        if parsed.scheme in ("http", "https") and parsed.host:
            hosts.add(_authority(parsed))
    return hosts


def _image_type(body: bytes) -> str | None:
    """The image type `body` starts like; None if it is none of the formats a canvas draws."""
    for signature, content_type in _SIGNATURES:
        if body.startswith(signature):
            return content_type
    return "image/webp" if body[:4] == b"RIFF" and body[8:12] == b"WEBP" else None


def _authority(url: httpx.URL) -> str:
    """The URL's host, with ":port" if it names one other than its scheme's (httpx drops that)."""
    return url.host if url.port is None else f"{url.host}:{url.port}"


class ArtProxy:
    """Fetches allowed art, and keeps the last CACHE_SIZE images for CACHE_S seconds.

    `speaker_ips()` and `station_hosts()` are asked at each fetch, so a Discover or a new station
    counts at once; a URL no longer allowed is refused even if its image is kept. `clock` is
    monotonic seconds.
    """

    def __init__(
        self,
        http: httpx.Client,
        speaker_ips: Callable[[], set[str]],
        station_hosts: Callable[[], set[str]],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._speaker_ips = speaker_ips
        self._station_hosts = station_hosts
        self._clock = clock
        self._cache: OrderedDict[str, _Art] = OrderedDict()
        self._lock = threading.Lock()

    def fetch(self, url: str) -> tuple[bytes, str]:
        """The image at `url` and its content type. ArtNotAllowed if the hub doesn't fetch from
        there; ArtUnavailable if it can't be had."""
        target = self._allowed(url)
        key = str(target)
        art = self._kept(key)
        if art is None:
            art = self._get(target)
            self._keep(key, art)
        return art.body, art.content_type

    # -- the allowlist -----------------------------------------------------

    def _allowed(self, url: str) -> httpx.URL:
        """`url` as httpx will request it, checked against the allowlist.

        It is checked as httpx parsed it, and that parsed URL is what is requested, so no other
        parser's reading of it matters.
        """
        try:
            target = httpx.URL(url)
        except httpx.InvalidURL:
            _LOG.debug("art refused: not a URL")
            raise ArtNotAllowed from None
        if not target.userinfo and (
            self._from_a_speaker(target)
            or self._from_spotify(target)
            or self._from_a_station(target)
        ):
            return target
        _LOG.debug("art refused from %r", target.host)
        raise ArtNotAllowed

    def _from_a_speaker(self, url: httpx.URL) -> bool:
        return (
            url.scheme == "http"
            and url.port == SPEAKER_PORT
            and url.path == "/getaa"
            and url.host in self._speaker_ips()
        )

    @staticmethod
    def _from_spotify(url: httpx.URL) -> bool:
        host = url.host
        spotify = host == _SPOTIFY_HOST or host.endswith(_SPOTIFY_DOMAINS)
        return url.scheme == "https" and url.port is None and spotify

    def _from_a_station(self, url: httpx.URL) -> bool:
        return url.scheme in ("http", "https") and _authority(url) in self._station_hosts()

    # -- fetching ----------------------------------------------------------

    def _get(self, url: httpx.URL) -> _Art:
        deadline = self._clock() + TIMEOUT_S
        try:
            with self._http.stream(
                "GET",
                url,
                headers={"Accept-Encoding": "identity"},
                timeout=TIMEOUT_S,
                follow_redirects=False,
            ) as reply:
                content_type = self._check(url, reply)
                received = bytearray()
                for chunk in reply.iter_bytes():  # as sent: _check refused any encoding
                    received += chunk
                    if len(received) > MAX_BYTES:
                        raise self._unavailable(url, "over the size limit")
                    if self._clock() > deadline:
                        raise self._unavailable(url, "too slow")
        except httpx.HTTPError as e:
            raise self._unavailable(url, type(e).__name__) from None
        body = bytes(received)
        content_type = content_type or _image_type(body)
        if content_type is None:
            raise self._unavailable(url, "not an image")
        return _Art(body, content_type, self._clock())

    def _check(self, url: httpx.URL, reply: httpx.Response) -> str | None:
        """The reply's content type, before its body is read, if it is an image within the
        limits; None if it names none (its first bytes then tell)."""
        if reply.status_code != 200:
            raise self._unavailable(url, f"HTTP {reply.status_code}")
        content_type = reply.headers.get("Content-Type")
        if content_type is not None and not content_type.lower().startswith("image/"):
            raise self._unavailable(url, "not an image")
        if reply.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise self._unavailable(url, "encoded")
        length = reply.headers.get("Content-Length", "")
        if length.isdigit() and int(length) > MAX_BYTES:
            raise self._unavailable(url, "over the size limit")
        return content_type

    @staticmethod
    def _unavailable(url: httpx.URL, why: str) -> ArtUnavailable:
        _LOG.info("art from %s unavailable: %s", url.host, why)
        return ArtUnavailable()

    # -- the cache ---------------------------------------------------------

    def _kept(self, key: str) -> _Art | None:
        with self._lock:
            art = self._cache.get(key)
            if art is None:
                return None
            if self._clock() - art.fetched_at >= CACHE_S:
                del self._cache[key]
                return None
            self._cache.move_to_end(key)
            return art

    def _keep(self, key: str, art: _Art) -> None:
        with self._lock:
            self._cache[key] = art
            self._cache.move_to_end(key)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
