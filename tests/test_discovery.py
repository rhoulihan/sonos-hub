import socket
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sonos_hub import discovery
from sonos_hub.discovery import SpeakerInfo, discover, parse_device_description, probe_ip

FIXTURE = (Path(__file__).parent / "fixtures" / "device_description_play3.xml").read_bytes()
PLAY3 = SpeakerInfo("RINCON_000E58A1B2C301400", "192.168.1.21", "Living Room", "Sonos Play:3")


def test_multicast_results_used_without_scan():
    probed = []
    r = discover(
        "192.168.1.0/30",
        multicast=lambda: [SpeakerInfo("U1", "1.1.1.1", "Patio", "Connect:Amp")],
        probe=lambda ip: probed.append(ip),
    )
    assert [s.uuid for s in r] == ["U1"] and probed == []


def test_falls_back_to_subnet_scan_and_dedupes():
    hits = {
        "10.0.0.1": SpeakerInfo("U1", "10.0.0.1", "A", "Play:3"),
        "10.0.0.2": SpeakerInfo("U1", "10.0.0.2", "A", "Play:3"),
    }
    r = discover("10.0.0.0/30", multicast=list, probe=hits.get)
    assert [s.uuid for s in r] == ["U1"]


def test_scan_probes_every_host_and_keeps_subnet_order():
    probed = []

    def probe(ip):
        probed.append(ip)  # list.append is thread-safe
        return SpeakerInfo(f"U{ip.rsplit('.', 1)[1]}", ip, "Room", "Play:3")

    r = discover("10.0.0.0/29", multicast=list, probe=probe)
    hosts = [f"10.0.0.{i}" for i in range(1, 7)]
    assert sorted(probed) == hosts
    assert [s.ip for s in r] == hosts


def test_multicast_duplicates_are_deduped():
    a = SpeakerInfo("U1", "10.0.0.1", "A", "Play:3")
    r = discover("10.0.0.0/30", multicast=lambda: [a, a], probe=lambda ip: None)
    assert r == [a]


def test_parse_device_description():
    info = parse_device_description(FIXTURE, ip="192.168.1.21")
    assert info == PLAY3


def test_parse_device_description_accepts_str():
    assert parse_device_description(FIXTURE.decode(), ip="192.168.1.21") == PLAY3


@pytest.mark.parametrize(
    "xml",
    [
        b"not xml at all",
        b"<root><device/></root>",
        b'<root xmlns="urn:schemas-upnp-org:device-1-0"><device><UDN>uuid:X</UDN></device></root>',
    ],
    ids=["not-xml", "no-upnp-device", "missing-fields"],
)
def test_parse_rejects_non_sonos_documents(xml):
    with pytest.raises(ValueError):
        parse_device_description(xml, ip="192.168.1.21")


@pytest.fixture
def speaker_http():
    """A local HTTP server serving the Play:3 description on /xml/device_description.xml."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = FIXTURE if self.path == "/xml/device_description.xml" else b""
            self.send_response(200 if body else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_probe_ip_reads_description_from_speaker(speaker_http, monkeypatch):
    monkeypatch.setattr(discovery, "SONOS_PORT", speaker_http)
    info = probe_ip("127.0.0.1")
    assert info == SpeakerInfo(PLAY3.uuid, "127.0.0.1", PLAY3.name, PLAY3.model)


def test_probe_ip_returns_none_when_port_closed(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    monkeypatch.setattr(discovery, "SONOS_PORT", free_port)
    assert probe_ip("127.0.0.1", timeout=0.2) is None


def test_probe_ip_ignores_proxy_settings(speaker_http, monkeypatch):
    # An http_proxy meant for the internet must not capture requests to speakers on the LAN.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        dead_proxy = f"http://127.0.0.1:{s.getsockname()[1]}"
    for name in ("http_proxy", "HTTP_PROXY"):
        monkeypatch.setenv(name, dead_proxy)
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    # A fresh default opener for urlopen, which would read the proxy env; restored afterwards.
    monkeypatch.setattr(urllib.request, "_opener", None)
    monkeypatch.setattr(discovery, "SONOS_PORT", speaker_http)
    assert probe_ip("127.0.0.1") == SpeakerInfo(PLAY3.uuid, "127.0.0.1", PLAY3.name, PLAY3.model)


def test_default_scan_probes_with_the_given_timeout(speaker_http, monkeypatch):
    monkeypatch.setattr(discovery, "SONOS_PORT", speaker_http)
    timeouts = []
    real_connect = socket.create_connection

    def spy(address, timeout, *args, **kwargs):
        timeouts.append(timeout)
        return real_connect(address, timeout, *args, **kwargs)

    monkeypatch.setattr(discovery.socket, "create_connection", spy)
    r = discover("127.0.0.1/32", multicast=list, timeout=0.25)
    assert r == [SpeakerInfo(PLAY3.uuid, "127.0.0.1", PLAY3.name, PLAY3.model)]
    assert timeouts[0] == 0.25  # the port-1400 precheck; the HTTP fetch connects again after it


class _Zone:
    def __init__(self, ip):
        self.ip_address = ip


def test_soco_multicast_probes_each_zone_in_ip_order(monkeypatch):
    zones = {_Zone("192.168.1.100"), _Zone("192.168.1.21"), _Zone("192.168.1.9")}
    monkeypatch.setattr(discovery.soco, "discover", lambda **kw: zones)
    monkeypatch.setattr(
        discovery,
        "probe_ip",
        lambda ip: None if ip == "192.168.1.9" else SpeakerInfo(ip, ip, "R", "M"),
    )
    assert [s.ip for s in discovery.soco_multicast()] == ["192.168.1.21", "192.168.1.100"]


@pytest.mark.parametrize("outcome", [None, OSError("no multicast route")], ids=["none", "error"])
def test_soco_multicast_returns_empty_when_nothing_answers(monkeypatch, outcome):
    def fake_discover(**kw):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(discovery.soco, "discover", fake_discover)
    assert discovery.soco_multicast() == []


def test_discover_endpoint_persists(client, discover, settings, store, fake, ids):
    patio = ids["Patio"]
    store.upsert_speaker(patio, "192.168.1.24", "Patio", "Sonos Connect:Amp")
    discover.return_value = [SpeakerInfo(patio, "192.168.1.99", "Patio", "Sonos Connect:Amp")]
    r = client.post("/api/discover")

    assert r.status_code == 200
    assert r.json() == {
        "found": [
            {"uuid": patio, "ip": "192.168.1.99", "name": "Patio", "model": "Sonos Connect:Amp"}
        ]
    }
    discover.assert_called_once_with(settings.subnet)
    # Same UUID at a new IP updates the cached row, and the gateway is reloaded with it.
    assert store.speakers() == [(patio, "192.168.1.99")]
    assert fake.calls == [("load", [(patio, "192.168.1.99")])]
    assert fake.snapshot().rooms[patio].ip == "192.168.1.99"


def test_discover_endpoint_refreshes_the_state(deaf_client, discover, ids):
    patio = ids["Patio"]
    discover.return_value = [SpeakerInfo(patio, "192.168.1.99", "Patio", "Sonos Connect:Amp")]
    assert deaf_client.post("/api/discover").status_code == 200
    assert deaf_client.get("/api/state").json()["rooms"][patio]["ip"] == "192.168.1.99"


def test_discover_endpoint_with_nothing_found(client, discover, store, fake):
    discover.return_value = []
    r = client.post("/api/discover")
    assert r.status_code == 200 and r.json() == {"found": []}
    assert store.speakers() == [] and fake.calls == [("load", [])]


def test_concurrent_discover_is_refused(client, discover):
    started, release = threading.Event(), threading.Event()

    def slow_discover(subnet):
        started.set()
        release.wait(5)
        return []

    discover.side_effect = slow_discover
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(client.post, "/api/discover")
        assert started.wait(5)
        second = client.post("/api/discover")
        release.set()
        assert first.result(5).status_code == 200
    assert (second.status_code, second.json()) == (409, {"error": "discover_in_progress"})
    assert client.post("/api/discover").status_code == 200  # free again once the first is done


def test_failed_discover_frees_the_lock(client, discover):
    discover.side_effect = RuntimeError("scan failed")
    with pytest.raises(RuntimeError):
        client.post("/api/discover")
    discover.side_effect = None
    assert client.post("/api/discover").status_code == 200


def test_the_test_apps_discover_the_fake_home(client):
    """conftest's apps never scan the LAN: they find the fake's own placeholder home."""
    names = sorted(s["name"] for s in client.post("/api/discover").json()["found"])
    assert names == ["Den", "Kitchen", "Living Room", "Patio"]


def test_by_default_discover_is_the_real_search(settings, fake, store, monkeypatch):
    """Without `discover_speakers`, POST /api/discover runs sonos_hub.discovery.discover."""
    from fastapi.testclient import TestClient

    from sonos_hub.api import create_app

    calls = []
    monkeypatch.setattr(discovery, "discover", lambda subnet: calls.append(subnet) or [])
    with TestClient(create_app(gateway=fake, store=store, settings=settings)) as c:
        assert c.post("/api/discover").json() == {"found": []}
    assert calls == [settings.subnet]


def test_fake_hub_discovers_its_own_home_and_never_the_network(settings, monkeypatch):
    """FAKE mode as `sonos-hub` builds it: Discover answers from the placeholder home."""
    from fastapi.testclient import TestClient

    from sonos_hub.main import build_app

    def network(*args, **kwargs):
        raise AssertionError("FAKE mode touched the network")

    monkeypatch.setattr(discovery, "discover", network)
    monkeypatch.setattr(discovery, "soco_multicast", network)
    monkeypatch.setattr(discovery, "probe_ip", network)
    app = build_app(settings)
    with TestClient(app) as client:
        r = client.post("/api/discover")
        assert r.status_code == 200
        found = sorted(r.json()["found"], key=lambda s: s["name"])
        assert [(s["name"], s["model"], s["ip"]) for s in found] == [
            ("Den", "Play:3", "192.168.1.22"),
            ("Kitchen", "Play:5", "192.168.1.23"),
            ("Living Room", "Play:3", "192.168.1.21"),
            ("Patio", "Connect:Amp", "192.168.1.24"),
        ]
        # Saved and loaded as a real Discover's speakers are.
        assert sorted(row[2] for row in app.state.store.speaker_rows()) == [
            "Den",
            "Kitchen",
            "Living Room",
            "Patio",
        ]
        assert app.state.gateway.calls[-1][0] == "load"
