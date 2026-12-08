"""Live-test values come from the environment or the repo's gitignored .env, never from git."""

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from sonos_hub.discovery import SpeakerInfo, discover
from sonos_hub.soco_gateway import SocoGateway

_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def _dotenv() -> dict[str, str]:
    """KEY=VALUE lines of .env (comments and blank lines skipped, surrounding quotes dropped)."""
    if not _ENV_FILE.is_file():
        return {}
    values = {}
    for line in _ENV_FILE.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    return values


def live_env(name: str) -> str:
    """`name` from the environment, else from .env; skips the test if it is unset or empty."""
    value = os.environ.get(name) or _dotenv().get(name, "")
    if not value:
        pytest.skip(f"{name} is not set (see .env.example)")
    return value


@pytest.fixture
def live_subnet() -> str:
    return live_env("SONOS_HUB_SUBNET")


@pytest.fixture
def live_rooms() -> list[str]:
    """Room names expected on the LAN, from comma-separated SONOS_HUB_LIVE_ROOMS."""
    rooms = [r.strip() for r in live_env("SONOS_HUB_LIVE_ROOMS").split(",") if r.strip()]
    if not rooms:
        pytest.skip("SONOS_HUB_LIVE_ROOMS lists no rooms")
    return rooms


@pytest.fixture
def spotify_live() -> None:
    """Skips unless SONOS_HUB_SPOTIFY_LIVE is 1, which allows adding to (and then removing from)
    a stopped group's queue. Ask for it first, so a skip comes before any discovery."""
    if live_env("SONOS_HUB_SPOTIFY_LIVE") != "1":
        pytest.skip("SONOS_HUB_SPOTIFY_LIVE is not 1")


@pytest.fixture
def tempo_live() -> None:
    """Skips unless SONOS_HUB_TEMPO_LIVE is 1, which allows one real Deezer lookup of a well-known
    song: its artist and title are all that is sent."""
    if live_env("SONOS_HUB_TEMPO_LIVE") != "1":
        pytest.skip("SONOS_HUB_TEMPO_LIVE is not 1")


@pytest.fixture
def found(live_subnet) -> list[SpeakerInfo]:
    """The speakers a Discover finds on the live subnet."""
    return discover(live_subnet)


@pytest.fixture
def live_gateway(found) -> Iterator[Callable[..., SocoGateway]]:
    """Makes gateways loaded like the hub at startup: `extra_rows`, then the store rows from
    Discover, in load order. Every one is closed after the test, pass or fail, so no event
    subscription or listener is left on the real speakers.
    """
    made: list[SocoGateway] = []

    def make(*extra_rows: tuple[str, str, str, str]) -> SocoGateway:
        rows = [*extra_rows, *((s.uuid, s.ip, s.name, s.model) for s in found)]
        gateway = SocoGateway(1401, lambda: rows)
        made.append(gateway)
        gateway.load([(uuid, ip) for uuid, ip, _, _ in rows])
        return gateway

    try:
        yield make
    finally:
        for gateway in made:
            gateway.close()
