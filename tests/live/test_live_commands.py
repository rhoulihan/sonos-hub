"""Silent: a room's volume is set to the value it already has, its name to the name it already
has, and its settings to the ones it already has; everything else only reads. No real name or
setting is ever changed.

No playback is started and no grouping changes.
"""

import time

import pytest
import requests
from soco import SoCo

from sonos_hub.gateway import SETTING_RANGES, SpeakerUnreachable, offers_autoplay
from sonos_hub.soco_gateway import REQUEST_TIMEOUT, lists_line_in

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


def _description(ip: str) -> bytes:
    return requests.get(f"http://{ip}:1400/xml/device_description.xml", timeout=3).content


def test_every_online_rooms_settings_read_and_a_line_in_only_where_its_description_says(
    live_gateway,
):
    rooms = [r for r in live_gateway().snapshot().rooms.values() if r.online]
    if not rooms:
        pytest.skip("no room is online")
    gateway = live_gateway()
    for room in rooms:
        settings = gateway.room_settings(room.uuid)
        for key, (low, high) in SETTING_RANGES.items():
            assert low <= getattr(settings, key) <= high, (room.name, key)
        assert (settings.line_in is not None) == lists_line_in(_description(room.ip)), room.name
        if settings.line_in is not None:
            assert settings.line_in.name and 0 <= settings.line_in.level <= 100


def test_writing_a_rooms_settings_as_they_are_leaves_them_as_they_were(live_gateway, live_rooms):
    gateway = live_gateway()
    # One speaker alone, so no stereo partner is given its pair's values.
    rooms = [
        r
        for r in gateway.snapshot().rooms.values()
        if r.online and r.name in live_rooms and len(r.member_uuids) == 1
    ]
    if not rooms:
        pytest.skip("none of SONOS_HUB_LIVE_ROOMS is online on a speaker of its own")
    room = next((r for r in rooms if gateway.room_settings(r.uuid).line_in), rooms[0])
    zone = SoCo(room.ip)
    before = gateway.room_settings(room.uuid)
    channels = [
        zone.renderingControl.GetVolume([("InstanceID", 0), ("Channel", c)]) for c in ("LF", "RF")
    ]
    changes: dict = {
        "bass": before.bass,
        "treble": before.treble,
        "loudness": before.loudness,
        "status_light": before.status_light,
        "buttons_locked": before.buttons_locked,
    }
    if max(int(c["CurrentVolume"]) for c in channels) == 100:
        changes["balance"] = before.balance  # else it is not as the hub would set it: left alone
    if before.line_in is not None:
        line_in = before.line_in
        changes["line_in"] = {"name": line_in.name}
        if offers_autoplay():
            changes["line_in"] |= {
                "autoplay_room_uuid": line_in.autoplay_room_uuid,
                "autoplay_volume": line_in.autoplay_volume,
                "autoplay_include_linked": line_in.autoplay_include_linked,
            }
        levels = zone.audioIn.GetLineInLevel([])
        if levels["CurrentLeftLineInLevel"] == levels["CurrentRightLineInLevel"]:
            changes["line_in"]["level"] = line_in.level
        attributes = zone.audioIn.GetAudioInputAttributes([])
    gateway.update_room_settings(room.uuid, changes)
    assert gateway.room_settings(room.uuid) == before
    after = [
        zone.renderingControl.GetVolume([("InstanceID", 0), ("Channel", c)]) for c in ("LF", "RF")
    ]
    assert after == channels
    if before.line_in is not None:
        assert zone.audioIn.GetAudioInputAttributes([]) == attributes  # its icon too
