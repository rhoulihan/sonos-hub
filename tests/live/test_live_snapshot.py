"""Read-only: topology, playback, play mode, volume and mute reads; nothing is sent that changes
a speaker."""

import time

import pytest
import soco
from soco.core import PLAY_MODES  # SoCo's own: PlayMode -> (shuffle, repeat: False/True/"ONE")

from sonos_hub.soco_gateway import REQUEST_TIMEOUT

pytestmark = pytest.mark.live

# TEST-NET-1 (RFC 5737) is never assigned, so nothing answers here: an unplugged speaker.
UNPLUGGED = ("RINCON_000E58A1B2C901400", "192.0.2.1", "Unplugged", "Sonos Play:1")


def test_snapshot_has_every_listed_room_online(found, live_gateway, live_rooms):
    state = live_gateway().snapshot()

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


def test_unreachable_speaker_is_an_offline_room_and_fails_fast(live_gateway, live_rooms):
    gateway = live_gateway(UNPLUGGED)  # loaded first, so it is asked for the topology first
    start = time.monotonic()
    state = gateway.snapshot()
    elapsed = time.monotonic() - start

    unplugged = state.rooms[UNPLUGGED[0]]
    assert (unplugged.name, unplugged.online) == ("Unplugged", False)
    assert all(r.online for u, r in state.rooms.items() if u != UNPLUGGED[0])
    assert len(state.rooms) == len(live_rooms) + 1
    assert elapsed < REQUEST_TIMEOUT + 3, f"snapshot took {elapsed:.1f} s"


def test_each_groups_play_modes_are_its_coordinators(live_gateway):
    """Shuffle, repeat, crossfade and the sleep timer as the snapshot has them, against each
    coordinator's own replies (read with explicit arguments, so no 10 s description fetch)."""
    state = live_gateway().snapshot()
    instance = [("InstanceID", 0)]
    for group in state.groups:
        coordinator = state.rooms[group.coordinator_uuid]
        if not coordinator.online:
            continue
        transport = soco.SoCo(coordinator.ip).avTransport
        shuffle, repeat = PLAY_MODES[transport.GetTransportSettings(instance)["PlayMode"]]
        assert group.shuffle == shuffle, coordinator.name
        assert group.repeat == {False: "off", True: "all", "ONE": "one"}[repeat], coordinator.name
        crossfade = transport.GetCrossfadeMode(instance)["CrossfadeMode"]
        assert group.crossfade == (crossfade == "1"), coordinator.name
        left = transport.GetRemainingSleepTimerDuration(instance)["RemainingSleepTimerDuration"]
        if not left:
            assert group.sleep_remaining_s is None, coordinator.name
        else:  # it has run on since the snapshot read it
            hours, minutes, seconds = (int(part) for part in left.split(":"))
            now = hours * 3600 + minutes * 60 + seconds
            assert now <= group.sleep_remaining_s <= now + 5, coordinator.name
