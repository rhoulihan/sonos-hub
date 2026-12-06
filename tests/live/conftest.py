"""Live-test values come from the environment or the repo's gitignored .env, never from git."""

import os
from pathlib import Path

import pytest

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
