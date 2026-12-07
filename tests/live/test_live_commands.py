"""Silent: a room's volume is set to the value it already has, and its name to the name it
already has; everything else only reads. No real name is ever changed.

No playback is started and no grouping changes.
"""

import time

import pytest
from soco import SoCo

from sonos_hub.gateway import SpeakerUnreachable
from sonos_hub.soco_gateway import REQUEST_TIMEOUT

pytestmark = pytest.mark.live

# TEST-NET-1 (RFC 5737) is never assigned, so nothing answers here: an unplugged speaker.
UNPLUGGED = ("RINCON_000E58A1B2C901400", "192.0.2.1", "Unplugged", "Sonos Play:1")


def test_setting_a_room_to_its_current_volume_leaves_it_unchanged(live_gateway, live_rooms):
    gateway = live_gateway()
    room = next(r for r in gateway.snapshot().rooms.values() if r.name == live_rooms[0])
    zone = SoCo(room.ip)
    volume = zone.volume
    gateway.set_volume(room.uuid, volume)
    assert zone.volume == volume


def test_renaming_a_room_to_its_own_name_leaves_it_as_it_was(live_gateway, live_rooms):
    gateway = live_gateway()
    rooms = [r for r in gateway.snapshot().rooms.values() if r.online and r.name in live_rooms]
    if not rooms:
        pytest.skip("none of SONOS_HUB_LIVE_ROOMS is online")
    room = max(rooms, key=lambda r: len(r.member_uuids))  # a stereo pair, if there is one
    zone = SoCo(room.ip)
    before = zone.deviceProperties.GetZoneAttributes([])
    gateway.rename_room(room.uuid, before["CurrentZoneName"])  # the name it has: no change
    assert zone.deviceProperties.GetZoneAttributes([]) == before  # icon and configuration too
    after = gateway.snapshot().rooms[room.uuid]
    assert (after.name, after.member_uuids) == (room.name, room.member_uuids)


def test_every_room_answers_to_its_own_uid(live_gateway):
    # join() refuses a coordinator whose address answers with another uid; read-only check that
    # a real room (stereo pairs included) is never refused.
    for room in live_gateway().snapshot().rooms.values():
        assert SoCo(room.ip).uid == room.uuid, room.name


def test_command_to_an_unplugged_speaker_fails_fast_and_names_it(live_gateway):
    gateway = live_gateway(UNPLUGGED)
    start = time.monotonic()
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.set_volume(UNPLUGGED[0], 10)  # sent to 192.0.2.1, where nothing listens
    elapsed = time.monotonic() - start
    assert e.value.room_name == "Unplugged"
    assert elapsed < REQUEST_TIMEOUT + 1, f"took {elapsed:.1f} s"
