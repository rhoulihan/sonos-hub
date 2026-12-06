"""Read-only: topology, playback, volume and mute reads; nothing is sent that changes a speaker."""

import time

import pytest
import soco

from sonos_hub.discovery import SpeakerInfo, discover
from sonos_hub.soco_gateway import REQUEST_TIMEOUT, SocoGateway

pytestmark = pytest.mark.live

# TEST-NET-1 (RFC 5737) is never assigned, so nothing answers here: an unplugged speaker.
UNPLUGGED = ("RINCON_000E58A1B2C901400", "192.0.2.1", "Unplugged", "Sonos Play:1")


@pytest.fixture
def found(live_subnet) -> list[SpeakerInfo]:
    return discover(live_subnet)


def _gateway(found: list[SpeakerInfo], *extra_rows) -> SocoGateway:
    """A gateway loaded like the hub at startup: store rows from Discover, in load order."""
    rows = [*extra_rows, *((s.uuid, s.ip, s.name, s.model) for s in found)]
    gateway = SocoGateway(1401, lambda: rows)
    gateway.load([(uuid, ip) for uuid, ip, _, _ in rows])
    return gateway


def test_snapshot_has_every_listed_room_online(found, live_rooms):
    state = _gateway(found).snapshot()

    assert sorted(r.name for r in state.rooms.values()) == sorted(live_rooms)
    assert all(r.online for r in state.rooms.values())
    # SoCo's own topology reading, as a cross-check: one group per coordinator with a room.
    zone = soco.SoCo(found[0].ip)
    visible = zone.visible_zones
    coordinators = {g.coordinator.uid for g in zone.all_groups if g.members & visible}
    assert len(state.groups) == len(coordinators)
    assert {g.coordinator_uuid for g in state.groups} == coordinators
    art = [g.track.art_url for g in state.groups if g.track.art_url]
    assert all(url.startswith("http://") for url in art), art


def test_unreachable_speaker_is_an_offline_room_and_fails_fast(found, live_rooms):
    gateway = _gateway(found, UNPLUGGED)  # loaded first, so it is asked for the topology first
    start = time.monotonic()
    state = gateway.snapshot()
    elapsed = time.monotonic() - start

    unplugged = state.rooms[UNPLUGGED[0]]
    assert (unplugged.name, unplugged.online) == ("Unplugged", False)
    assert all(r.online for u, r in state.rooms.items() if u != UNPLUGGED[0])
    assert len(state.rooms) == len(live_rooms) + 1
    assert elapsed < REQUEST_TIMEOUT + 3, f"snapshot took {elapsed:.1f} s"
