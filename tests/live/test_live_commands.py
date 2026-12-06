"""Silent: a room's volume is set to the value it already has; everything else only reads.

No playback is started and no grouping changes.
"""

import time

import pytest
from soco import SoCo

from sonos_hub.discovery import SpeakerInfo, discover
from sonos_hub.gateway import SpeakerUnreachable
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


def test_setting_a_room_to_its_current_volume_leaves_it_unchanged(found, live_rooms):
    gateway = _gateway(found)
    room = next(r for r in gateway.snapshot().rooms.values() if r.name == live_rooms[0])
    zone = SoCo(room.ip)
    volume = zone.volume
    gateway.set_volume(room.uuid, volume)
    assert zone.volume == volume


def test_every_room_answers_to_its_own_uid(found):
    # join() refuses a coordinator whose address answers with another uid; read-only check that
    # a real room (stereo pairs included) is never refused.
    for room in _gateway(found).snapshot().rooms.values():
        assert SoCo(room.ip).uid == room.uuid, room.name


def test_command_to_an_unplugged_speaker_fails_fast_and_names_it(found):
    gateway = _gateway(found, UNPLUGGED)
    start = time.monotonic()
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.set_volume(UNPLUGGED[0], 10)  # sent to 192.0.2.1, where nothing listens
    elapsed = time.monotonic() - start
    assert e.value.room_name == "Unplugged"
    assert elapsed < REQUEST_TIMEOUT + 1, f"took {elapsed:.1f} s"
