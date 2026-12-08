"""The Host and Origin checks: no other web page, nor a name rebound to the hub, drives it."""

import pytest
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from sonos_hub import main
from sonos_hub.api import create_app
from sonos_hub.guard import HostOriginGuard

HUB = "192.168.1.10:8080"  # the hub machine, as a phone on the LAN reaches it
WS = f"ws://{HUB}/ws"  # in full: TestClient's websocket_connect ignores base_url
EVIL = "http://evil.example"


@pytest.fixture
def hub(settings, fake, store):
    with TestClient(create_app(fake, store, settings), base_url=f"http://{HUB}") as c:
        yield c


def _refused_ws(client: TestClient, **headers: str) -> int:
    """The close code of a /ws handshake the hub refuses."""
    with pytest.raises(WebSocketDisconnect) as e, client.websocket_connect(WS, headers=headers):
        pass
    return e.value.code


# -- Origin ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "origin",
    [EVIL, "http://192.168.1.10:9999", "http://192.168.1.11:8080", "null"],
    ids=["other-site", "other-port", "other-host", "opaque"],
)
def test_a_change_from_another_origin_is_forbidden_and_sends_nothing(hub, fake, origin):
    r = hub.post("/api/party", headers={"Origin": origin})
    assert (r.status_code, r.json()) == (403, {"error": "forbidden_origin"})
    assert fake.calls == []


def test_every_method_but_get_and_head_is_checked(hub, store):
    station = store.add_station("Example FM", "http://example.com/stream")
    r = hub.delete(f"/api/stations/{station.id}", headers={"Origin": EVIL})
    assert r.status_code == 403
    assert store.stations() == [station]


def test_a_live_socket_from_another_origin_is_closed_as_a_policy_violation(hub):
    assert _refused_ws(hub, Origin=EVIL) == 1008


def test_without_an_origin_changes_and_sockets_are_allowed(hub, fake):
    """curl and scripts send no Origin."""
    assert hub.post("/api/party").status_code == 204
    assert fake.calls == [("party",)]
    with hub.websocket_connect(WS) as ws:
        assert ws.receive_json()["type"] == "state"


def test_the_hubs_own_pages_are_allowed(hub, fake):
    own = {"Origin": f"http://{HUB}"}
    assert hub.post("/api/party", headers=own).status_code == 204
    with hub.websocket_connect(WS, headers=own) as ws:
        assert ws.receive_json()["type"] == "state"


def test_reads_are_not_checked_for_origin(hub):
    """A foreign page's browser keeps the reply from it: the hub sends no CORS headers."""
    r = hub.get("/api/state", headers={"Origin": EVIL})
    assert r.status_code == 200 and "access-control-allow-origin" not in r.headers


def test_reads_on_an_origin_checked_path_are_checked_for_origin():
    """For a read that makes the hub fetch from the network (GET /api/art)."""

    async def app(scope, receive, send):
        await JSONResponse({"path": scope["path"]})(scope, receive, send)

    c = TestClient(HostOriginGuard(app, origin_checked_paths=("/checked",)), f"http://{HUB}")
    r = c.get("/checked", headers={"Origin": EVIL})
    assert (r.status_code, r.json()) == (403, {"error": "forbidden_origin"})
    assert c.get("/checked").status_code == 200  # no Origin: curl, or the page's own <img>
    assert c.get("/checked", headers={"Origin": f"http://{HUB}"}).status_code == 200
    assert c.get("/other", headers={"Origin": EVIL}).status_code == 200
    assert c.get("/checked/more", headers={"Origin": EVIL}).status_code == 200  # exact path


def test_default_ports_match_an_origin_without_one(settings, fake, store):
    with TestClient(create_app(fake, store, settings), base_url="http://192.168.1.10") as c:
        assert c.post("/api/party", headers={"Origin": "http://192.168.1.10"}).status_code == 204
        assert c.post("/api/party", headers={"Origin": "http://192.168.1.10:80"}).status_code == 204


# -- Host --------------------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8080", "hub.local.evil.example"])
def test_a_foreign_host_name_is_refused(hub, host):
    """DNS rebinding: the attacker's name now points at the hub, so its page is same-origin."""
    for path in ("/api/state", "/"):
        r = hub.get(path, headers={"Host": host})
        assert (r.status_code, r.json()) == (400, {"error": "bad_host"})
    r = hub.post("/api/party", headers={"Host": host, "Origin": f"http://{host}"})
    assert r.status_code == 400


def test_a_live_socket_to_a_foreign_host_name_is_closed(hub):
    assert _refused_ws(hub, Host="evil.example", Origin=EVIL) == 1008


@pytest.mark.parametrize(
    "host",
    ["192.168.1.10", "10.0.0.5:1234", "[::1]:8080", "[fe80::1]", "localhost", "LOCALHOST:5173"],
)
def test_ip_literals_and_localhost_are_allowed_on_any_port(hub, host):
    assert hub.get("/api/state", headers={"Host": host}).status_code == 200


def test_configured_host_names_are_allowed(settings, fake, store):
    settings = settings.model_copy(update={"allowed_hosts": ("hub.local", "sonos.lan")})
    with TestClient(create_app(fake, store, settings), base_url="http://hub.local:8080") as c:
        assert c.get("/api/state").status_code == 200
        assert c.get("/api/state", headers={"Host": "SONOS.lan"}).status_code == 200
        own = {"Origin": "http://hub.local:8080"}
        assert c.post("/api/party", headers=own).status_code == 204
        assert c.get("/api/state", headers={"Host": "other.lan"}).status_code == 400


# -- the secure address, through Caddy ---------------------------------------------------------

SECURE = "sonos.home.example.com"


@pytest.fixture
def secure(settings, fake, store):
    """The hub behind Caddy, as uvicorn runs it (main): Caddy, on 127.0.0.1, passes each request
    on with its Host and X-Forwarded-Proto."""
    settings = settings.model_copy(update={"allowed_hosts": ("sonos", SECURE)})
    app = ProxyHeadersMiddleware(
        create_app(fake, store, settings), trusted_hosts=main.TRUSTED_PROXY
    )
    with TestClient(app, base_url=f"http://{SECURE}", client=(main.TRUSTED_PROXY, 50000)) as c:
        yield c


HTTPS = {"X-Forwarded-Proto": "https"}


def test_a_change_from_the_secure_page_is_allowed(secure, fake):
    for origin in (f"https://{SECURE}", f"https://{SECURE}:443", f"HTTPS://{SECURE.upper()}"):
        assert secure.post("/api/party", headers=HTTPS | {"Origin": origin}).status_code == 204
    assert len(fake.calls) == 3


@pytest.mark.parametrize(
    "origin",
    [f"http://{SECURE}", f"https://{SECURE}:8443", "https://evil.example", f"https://x.{SECURE}"],
    ids=["http-page", "other-port", "other-site", "other-host"],
)
def test_a_change_to_the_secure_address_from_another_origin_is_forbidden(secure, fake, origin):
    r = secure.post("/api/party", headers=HTTPS | {"Origin": origin})
    assert (r.status_code, r.json()) == (403, {"error": "forbidden_origin"})
    assert fake.calls == []


def test_the_secure_pages_live_socket_is_allowed(secure):
    headers = HTTPS | {"Origin": f"https://{SECURE}"}
    with secure.websocket_connect(f"ws://{SECURE}/ws", headers=headers) as ws:
        assert ws.receive_json()["type"] == "state"
    assert _refused_ws(secure, **HTTPS, Origin=f"http://{SECURE}") == 1008


def test_the_plain_http_names_still_work_through_caddy(secure, fake):
    # The TV keeps http://sonos: Caddy passes it on from port 80 with X-Forwarded-Proto: http.
    plain = {"Host": "sonos", "X-Forwarded-Proto": "http", "Origin": "http://sonos"}
    assert secure.post("/api/party", headers=plain).status_code == 204
    assert secure.post("/api/party", headers=plain | {"Origin": "https://sonos"}).status_code == 403


def test_only_caddy_is_believed_about_the_scheme(settings, fake, store):
    # From any other address X-Forwarded-Proto is ignored: the request stays http, and an https
    # Origin is another origin.
    settings = settings.model_copy(update={"allowed_hosts": (SECURE,)})
    app = ProxyHeadersMiddleware(
        create_app(fake, store, settings), trusted_hosts=main.TRUSTED_PROXY
    )
    with TestClient(app, base_url=f"http://{SECURE}", client=("192.168.1.30", 50000)) as c:
        r = c.post("/api/party", headers=HTTPS | {"Origin": f"https://{SECURE}"})
        assert r.status_code == 403


def test_the_secure_host_is_refused_unless_allowed(settings, fake, store):
    with TestClient(create_app(fake, store, settings), base_url=f"https://{SECURE}") as c:
        assert c.get("/api/state").status_code == 400


@pytest.mark.anyio
async def test_a_request_without_a_host_is_refused():
    reached, sent = [], []

    async def app(scope, receive, send):
        reached.append(scope)

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/", "scheme": "http", "headers": []}
    await HostOriginGuard(app)(scope, None, send)
    assert reached == [] and sent[0]["status"] == 400


@pytest.mark.anyio
async def test_lifespan_passes_through():
    reached = []

    async def app(scope, receive, send):
        reached.append(scope["type"])

    await HostOriginGuard(app)({"type": "lifespan"}, None, None)
    assert reached == ["lifespan"]
