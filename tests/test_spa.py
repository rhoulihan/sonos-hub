"""The built SPA served from settings.static_dir, beneath the API."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from sonos_hub.api import create_app

INDEX = "<!doctype html><title>Sonos Hub</title>"


@pytest.fixture
def dist(tmp_path):
    """A built SPA: index.html and two hashed assets."""
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(INDEX)
    (d / "assets" / "index-abc123.js").write_text("console.log('hub')")
    (d / "assets" / "index-abc123.css").write_text("body { margin: 0 }")
    return d


def spa_client(settings, fake, store, static_dir):
    settings = settings.model_copy(update={"static_dir": str(static_dir)})
    return TestClient(create_app(gateway=fake, store=store, settings=settings))


@pytest.fixture
def client(settings, fake, store, dist, read_once):
    with spa_client(settings, fake, store, dist) as c:
        yield read_once(c)


# -- the brief's tests -------------------------------------------------------------------------


def test_root_serves_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.text == INDEX
    assert r.headers["content-type"].startswith("text/html")


def test_any_page_path_serves_index(client):
    r = client.get("/rooms/anything")
    assert r.status_code == 200 and r.text == INDEX


def test_unknown_api_path_is_a_json_404(client):
    r = client.get("/api/nope")
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/json"
    assert r.json() == {"detail": "Not Found"}


# -- static files ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "media_type", "body"),
    [
        ("/assets/index-abc123.js", "text/javascript", "console.log('hub')"),
        ("/assets/index-abc123.css", "text/css", "body { margin: 0 }"),
    ],
)
def test_assets_are_served_with_their_media_type(client, path, media_type, body):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] == media_type
    assert r.text == body


def test_index_is_revalidated_on_every_load(client):
    """A cached index.html would name assets that a redeploy has replaced."""
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert client.get("/rooms").headers["cache-control"] == "no-cache"


def test_a_path_out_of_the_static_dir_is_not_served(client, dist):
    (dist.parent / "secret.txt").write_text("secret")
    r = client.get("/..%2fsecret.txt")
    assert "secret" not in r.text


# -- the API is untouched ----------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api", "/api/", "/api/groups/X/nope", "/ws", "/ws/x"])
def test_api_and_ws_paths_are_never_pages(client, path):
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 404
    assert r.json() == {"detail": "Not Found"}


def test_api_routes_still_answer(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_wrong_method_on_an_api_route_is_still_405(client, ids):
    assert client.get(f"/api/groups/{ids['Patio']}/play").status_code == 405


def test_a_post_to_a_page_path_is_refused(client):
    assert client.post("/rooms").status_code == 405


def test_the_websocket_still_works(client):
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state"


def test_a_websocket_to_an_unknown_path_is_closed(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/nope") as ws:
        ws.receive_json()


# -- no SPA built ------------------------------------------------------------------------------


def test_without_a_static_dir_the_api_still_works(settings, fake, store, tmp_path):
    with spa_client(settings, fake, store, tmp_path / "missing") as c:
        assert c.get("/api/health").status_code == 200
        r = c.get("/")
        assert r.status_code == 404
        assert r.json() == {"detail": "Not Found"}
