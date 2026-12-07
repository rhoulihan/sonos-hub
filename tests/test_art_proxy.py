"""ArtProxy against httpx.MockTransport: only the hub's own art sources, within its limits."""

import logging
from collections.abc import Callable, Iterator

import httpx
import pytest

from sonos_hub import art_proxy
from sonos_hub.art_proxy import (
    CACHE_S,
    CACHE_SIZE,
    MAX_BYTES,
    TIMEOUT_S,
    ArtNotAllowed,
    ArtProxy,
    ArtUnavailable,
    station_hosts,
)

SPEAKER = "192.168.1.21"
GETAA = f"http://{SPEAKER}:1400/getaa?s=1&u=x-sonos-spotify%3aspotify%253atrack%253aEXAMPLE"
LOGO_HOST = "logos.example.org"
JPEG = b"\xff\xd8\xff\xe0" + b"art" * 100


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Web:
    """The far end: answers each request with `reply(request)`, and keeps every request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.reply: Callable[[httpx.Request], httpx.Response] = lambda request: httpx.Response(
            200, headers={"Content-Type": "image/jpeg"}, content=JPEG
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.reply(request)


@pytest.fixture
def web() -> Web:
    return Web()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def proxy(web, clock) -> ArtProxy:
    # A client that would follow redirects and wait a minute: the proxy's own limits must hold.
    http = httpx.Client(transport=httpx.MockTransport(web), follow_redirects=True, timeout=60)
    return ArtProxy(http, lambda: {SPEAKER, "192.168.1.22"}, lambda: {LOGO_HOST}, clock=clock)


# -- what it fetches ---------------------------------------------------------------------------


def test_a_known_speakers_art_is_fetched_as_is(proxy, web):
    assert proxy.fetch(GETAA) == (JPEG, "image/jpeg")
    [request] = web.requests
    assert (request.method, str(request.url)) == ("GET", GETAA)
    timeout = request.extensions["timeout"]
    assert timeout == dict.fromkeys(("connect", "read", "write", "pool"), TIMEOUT_S)
    assert request.headers["Accept-Encoding"] == "identity"  # the cap counts what arrives


@pytest.mark.parametrize(
    "url",
    [
        "https://i.scdn.co/image/ab67616d0000b273EXAMPLE",
        "https://mosaic.scdn.co/640/ab67616d0000b273EXAMPLE",
        "https://image-cdn-ak.spotifycdn.com/image/ab67616d0000b273EXAMPLE",
        "https://I.SCDN.CO:443/image/ab67616d0000b273EXAMPLE",
    ],
)
def test_spotifys_image_hosts_are_fetched(proxy, web, url):
    assert proxy.fetch(url) == (JPEG, "image/jpeg")
    assert len(web.requests) == 1


@pytest.mark.parametrize(
    "url",
    [f"https://{LOGO_HOST}/stations/fm.png", f"http://{LOGO_HOST}/any/other.png?size=300"],
)
def test_a_saved_station_logos_host_is_fetched(proxy, web, url):
    assert proxy.fetch(url) == (JPEG, "image/jpeg")
    assert len(web.requests) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.99:1400/getaa?s=1&u=x",  # no speaker of the hub's
        f"http://{SPEAKER}:1401/getaa?s=1&u=x",  # the hub's own event port
        f"http://{SPEAKER}/getaa?s=1&u=x",
        f"http://{SPEAKER}:1400/xml/device_description.xml",
        f"http://{SPEAKER}:1400/getaa/../status",  # httpx would ask for /status
        f"http://{SPEAKER}:1400/getaaa?s=1",
        f"https://{SPEAKER}:1400/getaa?s=1&u=x",
        f"http://user:pass@{SPEAKER}:1400/getaa?s=1&u=x",
        f"http://{SPEAKER}:1400\\@example.com/getaa",  # httpx reads the host as example.com
        "https://example.com/cover.jpg",
        "http://i.scdn.co/image/ab67616d0000b273EXAMPLE",  # Spotify's, but not over https
        "https://i.scdn.co:8443/image/ab67616d0000b273EXAMPLE",
        "https://i.scdn.co.example.com/image/x",
        "https://evilscdn.co/image/x",
        "https://example.spotifycdn.com.example.net/image/x",
        f"https://{LOGO_HOST}:8443/fm.png",  # the logo's host, another port
        f"ftp://{LOGO_HOST}/fm.png",
        f"https://www.{LOGO_HOST}/fm.png",
        "file:///etc/passwd",
        "/getaa?s=1&u=x",
        "not a url",
        "http://0300.0250.1.21:1400/getaa",  # not a URL httpx will take
    ],
)
def test_anything_else_is_not_allowed_and_not_asked_for(proxy, web, url):
    with pytest.raises(ArtNotAllowed):
        proxy.fetch(url)
    assert web.requests == []


def test_the_allowed_speakers_and_hosts_are_asked_for_each_time(web, clock):
    """A Discover or a new station changes them while the hub runs."""
    speakers: set[str] = set()
    hosts: set[str] = set()
    http = httpx.Client(transport=httpx.MockTransport(web))
    proxy = ArtProxy(http, lambda: speakers, lambda: hosts, clock=clock)
    with pytest.raises(ArtNotAllowed):
        proxy.fetch(GETAA)
    speakers.add(SPEAKER)
    hosts.add(LOGO_HOST)
    assert proxy.fetch(GETAA)[0] == JPEG
    assert proxy.fetch(f"https://{LOGO_HOST}/fm.png")[0] == JPEG


def test_station_hosts_are_the_logo_urls_hosts_with_a_port_only_when_not_the_default():
    urls = [
        "https://Logos.Example.org/fm.png",
        "http://logos.example.org:80/am.png",
        "http://radio.example:8080/logo.png",
        None,
        "",
        "not a url",
        "/relative/logo.png",
    ]
    assert station_hosts(urls) == {"logos.example.org", "radio.example:8080"}


def test_a_logo_on_a_port_of_its_own_is_fetched_only_on_that_port(web, clock):
    http = httpx.Client(transport=httpx.MockTransport(web))
    hosts = station_hosts(["http://radio.example:8080/logo.png"])
    proxy = ArtProxy(http, set, lambda: hosts, clock=clock)
    assert proxy.fetch("http://radio.example:8080/other.png")[0] == JPEG
    for url in ("http://radio.example/logo.png", "https://radio.example:8443/logo.png"):
        with pytest.raises(ArtNotAllowed):
            proxy.fetch(url)


# -- what it refuses to pass on ----------------------------------------------------------------


def _chunks(total: int, size: int, sent: list[int]) -> Iterator[bytes]:
    while sum(sent) < total:
        sent.append(min(size, total - sum(sent)))
        yield b"x" * sent[-1]


@pytest.mark.parametrize(
    "reply",
    [
        lambda r: httpx.Response(302, headers={"Location": "https://i.scdn.co/image/x"}),
        lambda r: httpx.Response(404, headers={"Content-Type": "image/jpeg"}, content=JPEG),
        lambda r: httpx.Response(200, headers={"Content-Type": "text/html"}, content=b"<html>"),
        lambda r: httpx.Response(200, headers={"Content-Type": "text/html"}, content=JPEG),
        lambda r: httpx.Response(200, content=b"<html><script>"),  # no type, and no image
        lambda r: httpx.Response(200, content=b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
        lambda r: httpx.Response(
            200, headers={"Content-Type": "image/jpeg", "Content-Encoding": "gzip"}, content=b"x"
        ),
    ],
    ids=[
        "redirect",
        "not-found",
        "html",
        "html-typed-image",
        "untyped-html",
        "untyped-svg",
        "encoded",
    ],
)
def test_a_reply_that_is_no_image_is_unavailable(proxy, web, reply):
    web.reply = reply
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
    assert len(web.requests) == 1  # a redirect is not followed


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (JPEG, "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n" + b"png", "image/png"),
        (b"GIF89a" + b"gif", "image/gif"),
        (b"GIF87a" + b"gif", "image/gif"),
        (b"RIFF\x10\x00\x00\x00WEBPVP8 ", "image/webp"),
    ],
)
def test_a_reply_without_a_type_is_typed_by_its_first_bytes(proxy, web, body, content_type):
    """As an S1 speaker's /getaa sends its JPEG: with no Content-Type at all (checked live)."""
    web.reply = lambda r: httpx.Response(200, content=body)
    assert proxy.fetch(GETAA) == (body, content_type)


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("timed out"),
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("[Errno 113] No route to host"),
        httpx.RemoteProtocolError("peer closed connection"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_a_speaker_that_does_not_answer_in_time_is_unavailable(proxy, web, error):
    def fail(request: httpx.Request) -> httpx.Response:
        raise error

    web.reply = fail
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)


def test_more_than_2_mb_is_unavailable_and_the_rest_is_not_read(proxy, web):
    sent: list[int] = []
    total = MAX_BYTES + 500_000
    web.reply = lambda r: httpx.Response(
        200, headers={"Content-Type": "image/png"}, content=_chunks(total, 100_000, sent)
    )
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
    assert MAX_BYTES < sum(sent) <= MAX_BYTES + 100_000  # it stopped at the chunk past the cap


def test_exactly_2_mb_is_served(proxy, web):
    web.reply = lambda r: httpx.Response(
        200, headers={"Content-Type": "image/png"}, content=b"x" * MAX_BYTES
    )
    body, content_type = proxy.fetch(GETAA)
    assert (len(body), content_type) == (MAX_BYTES, "image/png")


def test_a_declared_length_over_2_mb_is_unavailable_before_any_of_it_is_read(proxy, web):
    sent: list[int] = []
    headers = {"Content-Type": "image/png", "Content-Length": str(MAX_BYTES + 1)}
    web.reply = lambda r: httpx.Response(
        200, headers=headers, content=_chunks(MAX_BYTES + 1, 100_000, sent)
    )
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
    assert sent == []


def test_art_that_trickles_in_for_longer_than_the_timeout_is_unavailable(proxy, web, clock):
    """Each read is within the timeout, but the whole of it is not."""

    def trickle() -> Iterator[bytes]:
        for _ in range(10):
            clock.now += TIMEOUT_S / 4
            yield b"x" * 10

    web.reply = lambda r: httpx.Response(
        200, headers={"Content-Type": "image/png"}, content=trickle()
    )
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)


# -- the cache ---------------------------------------------------------------------------------


def test_a_cached_image_is_served_without_asking_again(proxy, web, clock):
    assert proxy.fetch(GETAA) == proxy.fetch(GETAA) == (JPEG, "image/jpeg")
    assert len(web.requests) == 1
    clock.now += CACHE_S - 1
    proxy.fetch(GETAA)
    assert len(web.requests) == 1
    clock.now += 1  # 600 s on: asked again
    proxy.fetch(GETAA)
    assert len(web.requests) == 2


def test_the_least_recently_used_image_leaves_the_cache_first(proxy, web):
    urls = [f"https://i.scdn.co/image/{n}" for n in range(CACHE_SIZE + 1)]
    for url in urls[:CACHE_SIZE]:
        proxy.fetch(url)
    proxy.fetch(urls[0])  # used again: now the most recent
    proxy.fetch(urls[CACHE_SIZE])  # one too many: urls[1] goes
    web.requests.clear()
    proxy.fetch(urls[0])
    assert web.requests == []
    proxy.fetch(urls[1])
    assert [str(r.url) for r in web.requests] == [urls[1]]


def test_a_failure_is_not_cached(proxy, web):
    web.reply = lambda r: httpx.Response(503)
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
    web.reply = lambda r: httpx.Response(200, headers={"Content-Type": "image/jpeg"}, content=JPEG)
    assert proxy.fetch(GETAA) == (JPEG, "image/jpeg")


def test_a_cached_image_from_a_source_no_longer_allowed_is_refused(web, clock):
    speakers = {SPEAKER}
    http = httpx.Client(transport=httpx.MockTransport(web))
    proxy = ArtProxy(http, lambda: speakers, set, clock=clock)
    proxy.fetch(GETAA)
    speakers.clear()  # the speaker has a new address
    with pytest.raises(ArtNotAllowed):
        proxy.fetch(GETAA)


# -- logs --------------------------------------------------------------------------------------


def test_logs_name_the_host_only(proxy, web, caplog):
    """A speaker's art URL holds the track's URI; a logo's path may say what is listened to."""
    caplog.set_level(logging.DEBUG, logger=art_proxy.__name__)
    web.reply = lambda r: httpx.Response(500)
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
    with pytest.raises(ArtNotAllowed):
        proxy.fetch("https://example.com/private/cover.jpg?user=demo")
    assert SPEAKER in caplog.text and "example.com" in caplog.text
    for secret in ("getaa", "spotify", "EXAMPLE", "private", "cover", "demo"):
        assert secret not in caplog.text
    for error in (ArtUnavailable, ArtNotAllowed):
        assert "getaa" not in str(error()) and "example.com" not in str(error())


def test_the_production_client_follows_no_redirects_and_times_out(monkeypatch):
    with art_proxy.http_client() as http:
        assert http.follow_redirects is False
        assert http.timeout == httpx.Timeout(TIMEOUT_S)


def test_the_offline_client_never_reaches_the_network():
    """FAKE mode's: every fetch is unavailable."""
    proxy = ArtProxy(art_proxy.offline_client(), lambda: {SPEAKER}, set)
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
