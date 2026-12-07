"""ArtProxy against httpx.MockTransport: only the hub's own art sources, within its limits."""

import logging
import socket
from collections.abc import Callable, Iterator

import httpx
import pytest

from sonos_hub import art_proxy
from sonos_hub.art_proxy import (
    CACHE_BYTES,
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
PUBLIC = "93.184.215.14"  # a global address, as a logo host's name resolves to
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


class DNS:
    """The resolver: each name's addresses, every name asked kept. A name it lacks fails, as an
    unknown name does."""

    def __init__(self) -> None:
        self.names = {LOGO_HOST: [PUBLIC], "radio.example": [PUBLIC]}
        self.asked: list[str] = []

    def __call__(self, host: str) -> list[str]:
        self.asked.append(host)
        if host not in self.names:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return self.names[host]


@pytest.fixture
def web() -> Web:
    return Web()


@pytest.fixture
def dns() -> DNS:
    return DNS()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def proxy(web, clock, dns) -> ArtProxy:
    # A client that would follow redirects and wait a minute: the proxy's own limits must hold.
    http = httpx.Client(transport=httpx.MockTransport(web), follow_redirects=True, timeout=60)
    speakers = {SPEAKER, "192.168.1.22"}
    return ArtProxy(http, lambda: speakers, lambda: {LOGO_HOST}, clock=clock, resolve=dns)


def _proxy(web: Web, clock: Clock, dns: DNS, speakers=(), logos=()) -> ArtProxy:
    """A proxy for `speakers` and the hosts of the station logos `logos`."""
    http = httpx.Client(transport=httpx.MockTransport(web))
    hosts = station_hosts(logos)
    return ArtProxy(http, lambda: set(speakers), lambda: hosts, clock=clock, resolve=dns)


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
def test_spotifys_image_hosts_are_fetched(proxy, web, dns, url):
    assert proxy.fetch(url) == (JPEG, "image/jpeg")
    assert len(web.requests) == 1
    assert dns.asked == []  # Spotify's and the speakers' hosts are not looked up


@pytest.mark.parametrize(
    "url",
    [f"https://{LOGO_HOST}/stations/fm.png", f"http://{LOGO_HOST}/any/other.png?size=300"],
)
def test_a_saved_station_logos_host_is_fetched(proxy, web, dns, url):
    assert proxy.fetch(url) == (JPEG, "image/jpeg")
    assert len(web.requests) == 1
    assert dns.asked == [LOGO_HOST]  # it resolves to a global address


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.99:1400/getaa?s=1&u=x",  # no speaker of the hub's
        f"http://{SPEAKER}:1401/getaa?s=1&u=x",  # the hub's own event port
        f"http://{SPEAKER}/getaa?s=1&u=x",
        f"http://{SPEAKER}:1400/xml/device_description.xml",
        f"http://{SPEAKER}:1400/getaa/../status",  # httpx would ask for /status
        f"http://{SPEAKER}:1400/getaaa?s=1",
        f"http://{SPEAKER}:1400/%67etaa?s=1&u=x",  # httpx would decode it to /getaa
        f"http://{SPEAKER}:1400/getaa%3Fs=1",
        f"http://{SPEAKER}:+1400/getaa?s=1&u=x",  # httpx would read the port as 1400
        f"http://{SPEAKER}:01400/getaa?s=1&u=x",
        f"HTTP://{SPEAKER}:1400/getaa?s=1&u=x",
        f"http://{SPEAKER}:1400/getaa?s=1&u=x#more",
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
        "https://xn--a/x",  # a host httpx parses but can't decode (IDNA)
        "http://xn--a:8080/x",
        "https://xn--a.scdn.co/image/x",
    ],
)
def test_anything_else_is_not_allowed_and_not_asked_for(proxy, web, url):
    with pytest.raises(ArtNotAllowed):
        proxy.fetch(url)
    assert web.requests == []


def test_the_allowed_speakers_and_hosts_are_asked_for_each_time(web, clock, dns):
    """A Discover or a new station changes them while the hub runs."""
    speakers: set[str] = set()
    hosts: set[str] = set()
    http = httpx.Client(transport=httpx.MockTransport(web))
    proxy = ArtProxy(http, lambda: speakers, lambda: hosts, clock=clock, resolve=dns)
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
        "https://xn--a/logo.png",  # a host that can't be read: skipped, not fatal
        "http://radio.example:99999/logo.png",  # no such port
    ]
    assert station_hosts(urls) == {"logos.example.org", "radio.example:8080"}


def test_a_logo_on_a_port_of_its_own_is_fetched_only_on_that_port(web, clock, dns):
    proxy = _proxy(web, clock, dns, logos=["http://radio.example:8080/logo.png"])
    assert proxy.fetch("http://radio.example:8080/other.png")[0] == JPEG
    for url in ("http://radio.example/logo.png", "https://radio.example:8443/logo.png"):
        with pytest.raises(ArtNotAllowed):
            proxy.fetch(url)


def test_a_port_out_of_range_is_not_allowed_even_for_a_saved_host(web, clock, dns):
    http = httpx.Client(transport=httpx.MockTransport(web))
    proxy = ArtProxy(http, set, lambda: {f"{LOGO_HOST}:99999"}, clock=clock, resolve=dns)
    with pytest.raises(ArtNotAllowed):
        proxy.fetch(f"https://{LOGO_HOST}:99999/fm.png")
    assert web.requests == []


# -- a station logo's host must be out on the internet ----------------------------------------
# Any LAN client can save a station, so a logo's host could otherwise point the hub at itself or
# at the LAN. (A speaker's art is fetched only from the exact address of one of the hub's own.)


@pytest.mark.parametrize(
    "logo",
    [
        "http://localhost/x.png",
        "http://LOCALHOST./x.png",
        "http://127.0.0.1:8080/x.png",
        "http://2130706433/x.png",  # 127.0.0.1, all in one number
        "http://0x7f.1/x.png",  # and in hex
        "http://127.1/x.png",
        "http://0177.1/x.png",  # octal
        "http://017700000001/x.png",
        "http://0177.0.0.1/x.png",  # octal, refused by httpx itself
        "http://192.168.1.1/x.png",
        "http://10.0.0.5/x.png",
        "http://169.254.169.254/x.png",  # link-local: a cloud's metadata service
        "http://100.64.0.1/x.png",  # carrier-grade NAT
        "http://224.0.0.1/x.png",  # multicast
        "http://240.0.0.1/x.png",  # reserved
        "http://0.0.0.0/x.png",
        "http://[::1]/x.png",
        "http://[::ffff:127.0.0.1]/x.png",
        "http://[fe80::1]/x.png",
        "http://[fd12:3456::1]/x.png",  # unique local (a LAN's own IPv6)
    ],
)
def test_a_logo_host_that_is_no_global_address_is_not_allowed(web, clock, dns, logo):
    proxy = _proxy(web, clock, dns, logos=[logo])
    with pytest.raises(ArtNotAllowed):
        proxy.fetch(logo)
    assert web.requests == [] and dns.asked == []  # an address is not looked up


@pytest.mark.parametrize(
    "addresses",
    [["192.168.1.50"], [PUBLIC, "10.0.0.1"], ["::1"], ["224.0.0.5"], ["100.64.1.1"]],
    ids=["private", "one-of-several", "loopback-v6", "multicast", "cgnat"],
)
def test_a_logo_host_whose_name_leads_into_the_lan_is_not_allowed(web, clock, dns, addresses):
    dns.names["inside.example"] = addresses
    proxy = _proxy(web, clock, dns, logos=["https://inside.example/logo.png"])
    with pytest.raises(ArtNotAllowed):
        proxy.fetch("https://inside.example/logo.png")
    assert web.requests == []


def test_a_logo_host_is_looked_up_by_the_name_httpx_connects_to(web, clock, dns):
    """IDNA 2003 and 2008 spell some names apart: httpx connects to "faß" as xn--fa-hia, where
    the older encoding getaddrinfo uses for a Unicode name gives "fass"."""
    dns.names["xn--fa-hia.example"] = ["192.168.1.5"]
    dns.names["fass.example"] = [PUBLIC]
    proxy = _proxy(web, clock, dns, logos=["http://faß.example/logo.png"])
    with pytest.raises(ArtNotAllowed):
        proxy.fetch("http://faß.example/logo.png")
    assert dns.asked == ["xn--fa-hia.example"] and web.requests == []


def test_a_global_logo_address_is_fetched_without_a_lookup(web, clock, dns):
    proxy = _proxy(web, clock, dns, logos=[f"http://{PUBLIC}/logo.png"])
    assert proxy.fetch(f"http://{PUBLIC}/logo.png")[0] == JPEG
    assert dns.asked == []


@pytest.mark.parametrize("addresses", [None, []], ids=["unknown", "no-address"])
def test_a_logo_host_that_cant_be_resolved_is_unavailable(web, clock, dns, addresses):
    if addresses is not None:
        dns.names["gone.example"] = addresses
    proxy = _proxy(web, clock, dns, logos=["https://gone.example/logo.png"])
    with pytest.raises(ArtUnavailable):
        proxy.fetch("https://gone.example/logo.png")
    assert web.requests == []


def test_addresses_are_every_address_a_name_resolves_to(monkeypatch):
    def getaddrinfo(host, port, *args, **kwargs):
        assert (host, port) == (LOGO_HOST, None)
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, 0)),
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                ("2606:2800:21f:cb07:6820:80da:af6b:8b2c", 0, 0, 0),
            ),
        ]

    monkeypatch.setattr(art_proxy.socket, "getaddrinfo", getaddrinfo)
    assert art_proxy.addresses(LOGO_HOST) == [PUBLIC, "2606:2800:21f:cb07:6820:80da:af6b:8b2c"]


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


@pytest.mark.parametrize(
    "error",
    [
        OverflowError("port must be 0-65535."),
        UnicodeError("label too long"),
        RuntimeError("something unforeseen"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_any_other_failure_while_fetching_is_unavailable_and_logged_by_its_type(
    proxy, web, caplog, error
):
    caplog.set_level(logging.INFO, logger=art_proxy.__name__)

    def fail(request: httpx.Request) -> httpx.Response:
        raise error

    web.reply = fail
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
    assert type(error).__name__ in caplog.text and str(error) not in caplog.text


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


def test_a_reply_whose_headers_come_after_the_timeout_is_unavailable_unread(proxy, web, clock):
    sent: list[int] = []

    def slow(request: httpx.Request) -> httpx.Response:
        clock.now += TIMEOUT_S + 0.5  # each phase within httpx's limit, the whole of it not
        headers = {"Content-Type": "image/jpeg"}
        return httpx.Response(200, headers=headers, content=_chunks(1000, 100, sent))

    web.reply = slow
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


def test_the_cache_holds_at_most_32_mb(proxy, web):
    web.reply = lambda r: httpx.Response(
        200, headers={"Content-Type": "image/png"}, content=b"x" * MAX_BYTES
    )
    fits = CACHE_BYTES // MAX_BYTES
    urls = [f"https://i.scdn.co/image/{n}" for n in range(fits + 1)]
    for url in urls[:fits]:
        proxy.fetch(url)
    assert proxy.kept() == (fits, fits * MAX_BYTES)
    proxy.fetch(urls[fits])  # one more: the least recently used goes
    assert proxy.kept() == (fits, fits * MAX_BYTES)
    web.requests.clear()
    proxy.fetch(urls[0])
    assert len(web.requests) == 1


def test_images_past_their_time_leave_the_cache_when_another_comes(proxy, web, clock):
    proxy.fetch(GETAA)
    clock.now += CACHE_S
    proxy.fetch("https://i.scdn.co/image/new")
    assert proxy.kept() == (1, len(JPEG))


def test_a_failure_is_not_cached(proxy, web):
    web.reply = lambda r: httpx.Response(503)
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
    web.reply = lambda r: httpx.Response(200, headers={"Content-Type": "image/jpeg"}, content=JPEG)
    assert proxy.fetch(GETAA) == (JPEG, "image/jpeg")


def test_a_cached_image_from_a_source_no_longer_allowed_is_refused(web, clock, dns):
    speakers = {SPEAKER}
    http = httpx.Client(transport=httpx.MockTransport(web))
    proxy = ArtProxy(http, lambda: speakers, set, clock=clock, resolve=dns)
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


def test_the_production_client_follows_no_redirects_times_out_and_ignores_the_environment():
    """No proxy or .netrc from the environment: the request goes where it was checked to go."""
    with art_proxy.http_client() as http:
        assert http.follow_redirects is False
        assert http.timeout == httpx.Timeout(TIMEOUT_S)
        assert http.trust_env is False


def test_the_offline_client_never_reaches_the_network():
    """FAKE mode's: every fetch is unavailable."""
    proxy = ArtProxy(art_proxy.offline_client(), lambda: {SPEAKER}, set)
    with pytest.raises(ArtUnavailable):
        proxy.fetch(GETAA)
