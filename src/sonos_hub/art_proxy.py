"""ArtProxy: cover art and station logos fetched for the display, so its canvas can read them.

A canvas may read the pixels of a same-origin image only, and the display dithers the art into
dots: GET /api/art fetches it through the hub. An https page (the installed app) loads its lists'
http art here too: it may not load an http image itself. It fetches only from where the hub's own
art comes from, so it is no open proxy:

- a known speaker's art, exactly `http://<speaker IP>:1400/getaa?...`;
- Spotify's image hosts, `https://i.scdn.co/...`, `*.scdn.co` and `*.spotifycdn.com`;
- the hosts of the hub's saved station logos, over http or https, but only out on the internet.
  Any LAN client may save a station, so a logo's host is refused if it is `localhost`, an address
  that is not global (in any of the forms a socket takes, such as `2130706433` or `0x7f.1`), or a
  name any of whose addresses is not global. The LAN is reached only at the speakers' /getaa.

  The name is resolved here, and again by httpx when it connects: a name whose owner turns it to
  a LAN address in between (DNS rebinding) gets one fetch past the check. That window is accepted:
  the fetch is a GET, its reply must be an image, and no redirect is followed.

No redirect is followed, a fetch gives up after TIMEOUT_S, a reply over MAX_BYTES is dropped as
it streams in, and only an image passes: one typed image/*, or, untyped, one whose first bytes
are a JPEG's, PNG's, GIF's or WebP's (an S1 speaker's /getaa reply has no Content-Type). Logs
name a URL's host only: a speaker's art URL holds the track's URI.
"""

import ipaddress
import logging
import re
import socket
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from typing import NamedTuple

import httpx

_LOG = logging.getLogger(__name__)

# httpx's limit on connecting, sending, and each read. The fetch as a whole is given up once it
# has run over it, checked when the reply's headers come and after each chunk of its body: so a
# fetch takes at most about twice this.
TIMEOUT_S = 5
MAX_BYTES = 2_000_000
CACHE_SIZE = 64  # images kept, the least recently used dropped first
CACHE_S = 600  # how long one is kept; also how long the browser may keep it
CACHE_BYTES = 32_000_000  # bytes kept in all, the least recently used dropped first
SPEAKER_PORT = 1400
# A speaker's art URL, as SoCo makes it, checked as written: no other spelling of its port or path.
_SPEAKER_ART = re.compile(r"http://([0-9.]+):1400/getaa(?:\?[^#]*)?", re.ASCII)
_SPOTIFY_HOST = "i.scdn.co"
_SPOTIFY_DOMAINS = (".scdn.co", ".spotifycdn.com")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
# Image formats by their first bytes, for a reply that names no type.
_SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)

type Address = ipaddress.IPv4Address | ipaddress.IPv6Address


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


class _Target(NamedTuple):
    """An allowed URL, as httpx parsed it, and its host; `look_up` if the host is a name whose
    addresses must be checked before it is fetched from (a station logo's)."""

    url: httpx.URL
    host: str
    look_up: bool = False


def http_client() -> httpx.Client:
    """The client for fetching art in production. No proxy or .netrc from the environment: the
    request goes where it was checked to go."""
    return httpx.Client(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False)


def offline_client() -> httpx.Client:
    """FAKE mode's: it never reaches the network, so every fetch is unavailable."""

    def no_network(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("FAKE mode has no network", request=request)

    return httpx.Client(transport=httpx.MockTransport(no_network))


def addresses(host: str) -> list[str]:
    """Every address `host` resolves to, as a socket would connect to it; OSError if none."""
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def station_hosts(logo_urls: Iterable[str | None]) -> set[str]:
    """ArtProxy's `station_hosts` from the saved stations' logo URLs: each one's host, with
    ":port" when its port is not its scheme's own. One that can't be read is skipped."""
    hosts = set()
    for url in logo_urls:
        try:
            parsed = httpx.URL(url or "")
            if parsed.scheme in ("http", "https") and parsed.host and _port_ok(parsed):
                hosts.add(_authority(parsed))
        except (httpx.InvalidURL, ValueError):  # an IDNA error is a ValueError
            continue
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


def _port_ok(url: httpx.URL) -> bool:
    return url.port is None or 0 < url.port < 65536


def _literal(host: str) -> Address | None:
    """The address `host` is, if it is one, in any form a socket takes for one (inet_aton's
    `2130706433`, `0x7f.1` and `127.1` too); None for a name."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    try:
        return ipaddress.IPv4Address(socket.inet_aton(host))
    except OSError:
        return None


def _global(address: Address) -> bool:
    """Whether `address` is out on the internet: global, and not multicast, reserved,
    unspecified or carrier-grade NAT."""
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
        and address not in _CGNAT
    )


class ArtProxy:
    """Fetches allowed art, and keeps the last CACHE_SIZE images (CACHE_BYTES at most) for CACHE_S
    seconds.

    `speaker_ips()` and `station_hosts()` are asked at each fetch, so a Discover or a new station
    counts at once; a URL no longer allowed is refused even if its image is kept. `resolve(host)`
    gives a name's addresses (default `addresses`, looked up when called). `clock` is monotonic
    seconds.
    """

    def __init__(
        self,
        http: httpx.Client,
        speaker_ips: Callable[[], set[str]],
        station_hosts: Callable[[], set[str]],
        clock: Callable[[], float] = time.monotonic,
        resolve: Callable[[str], list[str]] | None = None,
    ) -> None:
        self._http = http
        self._speaker_ips = speaker_ips
        self._station_hosts = station_hosts
        self._clock = clock
        self._resolve = resolve
        self._cache: OrderedDict[str, _Art] = OrderedDict()
        self._cached_bytes = 0
        self._lock = threading.Lock()

    def fetch(self, url: str) -> tuple[bytes, str]:
        """The image at `url` and its content type. ArtNotAllowed if the hub doesn't fetch from
        there; ArtUnavailable if it can't be had."""
        target = self._allowed(url)
        key = str(target.url)
        art = self._kept(key)
        if art is None:
            if target.look_up:
                self._check_addresses(target)
            art = self._get(target)
            self._keep(key, art)
        return art.body, art.content_type

    def kept(self) -> tuple[int, int]:
        """How many images the cache holds, and how many bytes."""
        with self._lock:
            return len(self._cache), self._cached_bytes

    # -- the allowlist -----------------------------------------------------

    def _allowed(self, url: str) -> _Target:
        """`url` as httpx will request it, checked against the allowlist.

        It is checked as httpx parsed it, and that parsed URL is what is requested, so no other
        parser's reading of it matters. A speaker's URL is also checked as written.
        """
        try:
            parsed = httpx.URL(url)
            host = parsed.host  # an IDNA error here is a ValueError
        except (httpx.InvalidURL, ValueError):
            _LOG.debug("art refused: not a URL with a host the hub can read")
            raise ArtNotAllowed from None
        if not parsed.userinfo and _port_ok(parsed):
            if self._from_a_speaker(url, parsed, host) or self._from_spotify(parsed, host):
                return _Target(parsed, host)
            if self._from_a_station(parsed, host):
                return _Target(parsed, host, look_up=_literal(host) is None)
        _LOG.debug("art refused from %r", host)
        raise ArtNotAllowed

    def _from_a_speaker(self, url: str, parsed: httpx.URL, host: str) -> bool:
        written = _SPEAKER_ART.fullmatch(url)
        return (
            written is not None
            and written.group(1) == host
            and (parsed.scheme, parsed.port, parsed.path) == ("http", SPEAKER_PORT, "/getaa")
            and host in self._speaker_ips()
        )

    @staticmethod
    def _from_spotify(url: httpx.URL, host: str) -> bool:
        spotify = host == _SPOTIFY_HOST or host.endswith(_SPOTIFY_DOMAINS)
        return url.scheme == "https" and url.port is None and spotify

    def _from_a_station(self, url: httpx.URL, host: str) -> bool:
        if url.scheme not in ("http", "https") or _authority(url) not in self._station_hosts():
            return False
        if host.rstrip(".") == "localhost":
            return False
        address = _literal(host)
        return address is None or _global(address)

    def _check_addresses(self, target: _Target) -> None:
        """A station logo's host name must resolve, and to global addresses only.

        The name looked up is the one httpx connects to: its IDNA 2008 ASCII form (raw_host). The
        decoded host would be encoded again by getaddrinfo with IDNA 2003, which spells some
        names otherwise ("faß" is "xn--fa-hia" to one and "fass" to the other).
        """
        host = target.host
        try:
            name = target.url.raw_host.decode("ascii")
            found = [_literal(a) for a in (self._resolve or addresses)(name)]
        except (OSError, UnicodeError) as e:
            _LOG.info("art from %s unavailable: %s", host, type(e).__name__)
            raise ArtUnavailable from None
        if not found:
            _LOG.info("art from %s unavailable: no address", host)
            raise ArtUnavailable
        if not all(a is not None and _global(a) for a in found):
            _LOG.info("art refused from %s: it leads into the LAN", host)
            raise ArtNotAllowed

    # -- fetching ----------------------------------------------------------

    def _get(self, target: _Target) -> _Art:
        deadline = self._clock() + TIMEOUT_S
        try:
            with self._http.stream(
                "GET",
                target.url,
                headers={"Accept-Encoding": "identity"},
                timeout=TIMEOUT_S,
                follow_redirects=False,
            ) as reply:
                content_type = self._check(target.host, reply)
                if self._clock() > deadline:
                    raise _unavailable(target.host, "too slow")
                received = bytearray()
                for chunk in reply.iter_bytes():  # as sent: _check refused any encoding
                    received += chunk
                    if len(received) > MAX_BYTES:
                        raise _unavailable(target.host, "over the size limit")
                    if self._clock() > deadline:
                        raise _unavailable(target.host, "too slow")
        except ArtUnavailable:
            raise
        # Broad: httpx's errors, and whatever else a far end can set off (a socket's
        # OverflowError, an IDNA UnicodeError): one fetch fails, never the route.
        except Exception as e:  # noqa: BLE001
            raise _unavailable(target.host, type(e).__name__) from None
        body = bytes(received)
        content_type = content_type or _image_type(body)
        if content_type is None:
            raise _unavailable(target.host, "not an image")
        return _Art(body, content_type, self._clock())

    @staticmethod
    def _check(host: str, reply: httpx.Response) -> str | None:
        """The reply's content type, before its body is read, if it is an image within the
        limits; None if it names none (its first bytes then tell)."""
        if reply.status_code != 200:
            raise _unavailable(host, f"HTTP {reply.status_code}")
        content_type = reply.headers.get("Content-Type")
        if content_type is not None and not content_type.lower().startswith("image/"):
            raise _unavailable(host, "not an image")
        if reply.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise _unavailable(host, "encoded")
        length = reply.headers.get("Content-Length", "")
        if length.isdigit() and int(length) > MAX_BYTES:
            raise _unavailable(host, "over the size limit")
        return content_type

    # -- the cache ---------------------------------------------------------

    def _kept(self, key: str) -> _Art | None:
        with self._lock:
            art = self._cache.get(key)
            if art is None:
                return None
            if self._clock() - art.fetched_at >= CACHE_S:
                self._drop(key)
                return None
            self._cache.move_to_end(key)
            return art

    def _keep(self, key: str, art: _Art) -> None:
        """Keep `art`, after dropping what is past its time; then the least recently used, while
        there are too many images or bytes."""
        with self._lock:
            now = self._clock()
            for old in [k for k, a in self._cache.items() if now - a.fetched_at >= CACHE_S]:
                self._drop(old)
            if key in self._cache:
                self._drop(key)
            self._cache[key] = art
            self._cached_bytes += len(art.body)
            while len(self._cache) > CACHE_SIZE or self._cached_bytes > CACHE_BYTES:
                self._drop(next(iter(self._cache)))

    def _drop(self, key: str) -> None:
        """The lock held."""
        self._cached_bytes -= len(self._cache.pop(key).body)


def _unavailable(host: str, why: str) -> ArtUnavailable:
    _LOG.info("art from %s unavailable: %s", host, why)
    return ArtUnavailable()
