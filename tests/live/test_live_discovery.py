"""Read-only: SSDP search and device-description fetches; nothing is sent to the speakers."""

import pytest

from sonos_hub.discovery import SpeakerInfo, discover

pytestmark = pytest.mark.live


def _assert_finds(found: list[SpeakerInfo], rooms: list[str]) -> None:
    missing = set(rooms) - {s.name for s in found}
    assert not missing, f"rooms not found: {sorted(missing)}"
    assert len(found) >= len(rooms)
    assert len({s.uuid for s in found}) == len(found)
    assert all(s.uuid.startswith("RINCON_") for s in found)


def test_discover_finds_every_listed_room(live_subnet, live_rooms):
    _assert_finds(discover(live_subnet), live_rooms)


def test_subnet_scan_alone_finds_every_listed_room(live_subnet, live_rooms):
    _assert_finds(discover(live_subnet, multicast=list), live_rooms)
