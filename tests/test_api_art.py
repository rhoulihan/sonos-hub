"""GET /api/art: the art pass-through as the display asks for it, behind the Host/Origin guard."""

import logging
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from sonos_hub import art_proxy
from sonos_hub.api import create_app
from sonos_hub.main import build_app

HUB = "192.168.1.10:8080"
LIVING_ROOM = "192.168.1.21"  # the placeholder home's Living Room speaker
GETAA = f"http://{LIVING_ROOM}:1400/getaa?s=1&u=x-sonos-spotify%3aspotify%253atrack%253aEXAMPLE"
PNG = b"\x89PNG\r\n\x1a\n" + b"art" * 50


class Web:
    """The far end of the art client: every request kept, each answered with `reply(request)`."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.reply: Callable[[httpx.Request], httpx.Response] = lambda request: httpx.Response(
            200, headers={"Content-Type": "image/png"}, content=PNG
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.reply(request)


@pytest.fixture
def web() -> Web:
    return Web()


@pytest.fixture
def hub(settings, fake, store, web, read_once):
    http = httpx.Client(transport=httpx.MockTransport(web))
    app = create_app(fake, store, settings, art_http=http)
    with TestClient(app, base_url=f"http://{HUB}") as c:
        yield read_once(c)


def test_a_speakers_art_comes_back_as_the_image_it_is(hub, web):
    r = hub.get("/api/art", params={"u": GETAA})
    assert (r.status_code, r.content) == (200, PNG)
    assert r.headers["Content-Type"] == "image/png"
    assert r.headers["Cache-Control"] == "max-age=600"
    [request] = web.requests
    assert str(request.url) == GETAA


def test_the_image_is_never_run_as_a_page_of_the_hubs(hub):
    """An SVG logo opened as a page of the hub's must not run its scripts there."""
    r = hub.get("/api/art", params={"u": GETAA})
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in r.headers["Content-Security-Policy"]
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]


def test_a_saved_stations_logo_host_is_allowed(hub, web, store):
    store.add_station("Example FM", "http://example.com/stream", "https://logos.example.org/fm.png")
    r = hub.get("/api/art", params={"u": "https://logos.example.org/fm-large.png"})
    assert r.status_code == 200 and len(web.requests) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.99:1400/getaa?s=1&u=x",  # no speaker of the hub's
        f"http://{LIVING_ROOM}:1400/status",
        "https://example.com/cover.jpg",
        "https://logos.example.org/fm.png",  # no station has this logo host
    ],
)
def test_any_other_url_is_403_and_never_fetched(hub, web, url):
    r = hub.get("/api/art", params={"u": url})
    assert (r.status_code, r.json()) == (403, {"error": "art_not_allowed"})
    assert web.requests == []


@pytest.mark.parametrize(
    "reply",
    [
        lambda r: httpx.Response(302, headers={"Location": "https://i.scdn.co/image/x"}),
        lambda r: httpx.Response(200, headers={"Content-Type": "text/html"}, content=b"<html>"),
    ],
    ids=["redirect", "html"],
)
def test_art_that_cant_be_had_is_502(hub, web, reply):
    web.reply = reply
    r = hub.get("/api/art", params={"u": GETAA})
    assert (r.status_code, r.json()) == (502, {"error": "art_unavailable"})


def test_a_speaker_that_times_out_is_502_and_logged_by_its_host_only(hub, web, caplog):
    """(main sets httpx's own logger, which names every URL, to WARNING.)"""
    caplog.set_level(logging.DEBUG, logger="sonos_hub")

    def hang(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    web.reply = hang
    r = hub.get("/api/art", params={"u": GETAA})
    assert (r.status_code, r.json()) == (502, {"error": "art_unavailable"})
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("sonos_hub"))
    assert LIVING_ROOM in logged
    assert "getaa" not in logged and "EXAMPLE" not in logged


def test_a_foreign_origin_is_403_from_the_guard_and_nothing_is_fetched(hub, web):
    """The pass-through makes the hub fetch: unlike other reads, another page may not use it."""
    r = hub.get("/api/art", params={"u": GETAA}, headers={"Origin": "http://evil.example"})
    assert (r.status_code, r.json()) == (403, {"error": "forbidden_origin"})
    assert web.requests == []


def test_the_hubs_own_page_and_no_origin_are_allowed(hub):
    assert hub.get("/api/art", params={"u": GETAA}).status_code == 200
    own = {"Origin": f"http://{HUB}"}
    assert hub.get("/api/art", params={"u": GETAA}, headers=own).status_code == 200


@pytest.mark.parametrize("params", [{}, {"u": ""}, {"u": "https://i.scdn.co/" + "x" * 1983}])
def test_a_missing_empty_or_too_long_url_is_422(hub, web, params):
    r = hub.get("/api/art", params=params)
    assert r.status_code == 422
    assert "x" * 100 not in r.text  # the 422 doesn't echo what was sent
    assert web.requests == []


def test_a_url_of_2000_characters_is_taken(hub, web):
    url = "https://i.scdn.co/image/" + "x" * (2000 - len("https://i.scdn.co/image/"))
    assert hub.get("/api/art", params={"u": url}).status_code == 200


def test_the_apps_own_art_client_is_closed_at_shutdown(settings, fake, store, monkeypatch):
    made = []

    def http_client() -> httpx.Client:
        made.append(httpx.Client(transport=httpx.MockTransport(Web())))
        return made[-1]

    monkeypatch.setattr(art_proxy, "http_client", http_client)
    with TestClient(create_app(fake, store, settings)) as c:
        c.get("/api/health")
        assert not made[0].is_closed
    assert made[0].is_closed


def test_fake_mode_fetches_no_art(settings, read_once):
    """FAKE mode never touches the network: its art client has none."""
    with TestClient(build_app(settings)) as c:
        r = read_once(c).get("/api/art", params={"u": GETAA})
    assert (r.status_code, r.json()) == (502, {"error": "art_unavailable"})
