"""FAKE mode's placeholder covers: original pictures drawn by the hub, served as PNGs."""

import struct
import zlib

import pytest
from fastapi.testclient import TestClient

from sonos_hub import fake_art
from sonos_hub.api import create_app
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.main import build_app

SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunks(png: bytes) -> dict[bytes, bytes]:
    """The PNG's chunks by type (IDAT joined), each one's CRC checked."""
    assert png.startswith(SIGNATURE)
    chunks: dict[bytes, bytes] = {}
    at = len(SIGNATURE)
    while at < len(png):
        (length,) = struct.unpack(">I", png[at : at + 4])
        kind, data = png[at + 4 : at + 8], png[at + 8 : at + 8 + length]
        (crc,) = struct.unpack(">I", png[at + 8 + length : at + 12 + length])
        assert crc == zlib.crc32(kind + data)
        chunks[kind] = chunks.get(kind, b"") + data
        at += 12 + length
    return chunks


def _luma(png: bytes) -> list[float]:
    """Each pixel's luminance (0-1), row by row, of an 8-bit RGB PNG with no row filters."""
    chunks = _chunks(png)
    width, height = struct.unpack(">II", chunks[b"IHDR"][:8])
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = 1 + 3 * width
    out = []
    for y in range(height):
        row = raw[y * stride : (y + 1) * stride]
        assert row[0] == 0  # filter: none
        for x in range(width):
            r, g, b = row[1 + 3 * x : 4 + 3 * x]
            out.append((0.3 * r + 0.59 * g + 0.11 * b) / 255)
    return out


@pytest.mark.parametrize("name", fake_art.COVERS)
def test_each_cover_is_an_rgb_png_over_twice_the_displays_art(name):
    png = fake_art.png(name)
    chunks = _chunks(png)
    assert set(chunks) == {b"IHDR", b"IDAT", b"IEND"}
    width, height, depth, colour, *_ = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
    assert (width, height, depth, colour) == (fake_art.SIZE, fake_art.SIZE, 8, 2)
    assert fake_art.SIZE > 2 * 64  # scaled down in steps, as real art is
    assert len(zlib.decompress(chunks[b"IDAT"])) == height * (1 + 3 * width)


@pytest.mark.parametrize("name", fake_art.COVERS)
def test_each_cover_has_shapes_to_see_bright_and_dark(name):
    luma = sorted(_luma(fake_art.png(name)))
    dark, bright = luma[len(luma) // 10], luma[len(luma) * 9 // 10]
    assert bright - dark > 0.4


def test_the_covers_differ_and_are_drawn_once():
    assert len(fake_art.COVERS) == 3
    pngs = [fake_art.png(name) for name in fake_art.COVERS]
    assert len(set(pngs)) == 3
    assert fake_art.png(fake_art.COVERS[0]) is pngs[0]


def test_fake_mode_serves_the_covers(settings):
    with TestClient(build_app(settings)) as c:
        for name in fake_art.COVERS:
            r = c.get(fake_art.url(name))
            assert r.status_code == 200
            assert r.headers["Content-Type"] == "image/png"
            assert r.content == fake_art.png(name)
        assert c.get("/api/fake-art/nothing.png").status_code == 404


def test_the_real_hub_has_no_fake_art(fake, store, settings):
    with TestClient(create_app(fake, store, settings)) as c:
        assert c.get(fake_art.url(fake_art.COVERS[0])).status_code == 404


def test_fake_favorites_and_spotify_plays_have_covers():
    g = FakeGateway()
    assert [f.art_url for f in g.favorites()] == [
        fake_art.url("sunrise"),
        fake_art.url("radio"),
    ]
    patio = next(u for u, r in g.snapshot().rooms.items() if r.name == "Patio")
    g.play_favorite(patio, "FV:2/1")
    group = next(grp for grp in g.snapshot().groups if grp.coordinator_uuid == patio)
    assert group.track.art_url == fake_art.url("sunrise")
    g.play_spotify(patio, ["spotify:track:demotrack0000000000001"], "replace")
    group = next(grp for grp in g.snapshot().groups if grp.coordinator_uuid == patio)
    assert group.track.art_url == fake_art.url("record")
    assert [item.art_url for item in g.queue(patio)] == [fake_art.url("record")]
    g.play_from_queue(patio, 0)
    group = next(grp for grp in g.snapshot().groups if grp.coordinator_uuid == patio)
    assert group.track.art_url == fake_art.url("record")


def test_a_cover_url_is_a_path_on_the_hub():
    assert fake_art.url("sunrise") == "/api/fake-art/sunrise.png"
