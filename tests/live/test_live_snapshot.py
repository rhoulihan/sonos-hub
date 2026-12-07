"""Read-only: topology, playback, play mode, volume and mute reads; nothing is sent that changes
a speaker."""

import time

import httpx
import pytest
import soco
from soco.core import PLAY_MODES  # SoCo's own: PlayMode -> (shuffle, repeat: False/True/"ONE")

from sonos_hub import art_proxy
from sonos_hub.art_proxy import ArtProxy
from sonos_hub.soco_gateway import REQUEST_TIMEOUT
from sonos_hub.soco_library import parse_hms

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


def test_each_groups_position_and_length_are_read(live_gateway):
    """Position, length and queue place as the snapshot has them, against each coordinator's own
    GetPositionInfo and GetMediaInfo (read after it, so the position may have run on)."""
    before = time.time()
    state = live_gateway().snapshot()
    after = time.time()
    instance = [("InstanceID", 0)]
    for group in state.groups:
        coordinator = state.rooms[group.coordinator_uuid]
        if not coordinator.online:
            continue
        transport = soco.SoCo(coordinator.ip).avTransport
        info = transport.GetPositionInfo([*instance, ("Channel", "Master")])
        queue = transport.GetMediaInfo(instance)["CurrentURI"].startswith("x-rincon-queue:")
        position = parse_hms(info["RelTime"])
        if position is None:
            assert (group.position_s, group.position_at) == (None, None), coordinator.name
        else:
            assert group.position_s is not None and group.position_at is not None
            assert before <= group.position_at <= after, coordinator.name
            assert group.position_s <= position + 1, coordinator.name
            if group.transport != "PLAYING":
                assert group.position_s == position, coordinator.name
        length = parse_hms(info["TrackDuration"]) if queue else None
        assert group.duration_s == (length or None), coordinator.name
        track = int(info["Track"]) if queue and info["Track"].isdigit() else 0
        assert group.queue_position == (track or None), coordinator.name
        print(
            f"group {group.transport}: position {group.position_s}, length {group.duration_s},"
            f" queue place {group.queue_position}"
        )


def test_a_speakers_art_passes_through(live_gateway):
    """Read-only: each group's art from its speaker, as GET /api/art fetches it."""
    state = live_gateway().snapshot()
    ips = {room.ip for room in state.rooms.values()}
    art = [g.track.art_url for g in state.groups if g.track.art_url]
    speaker_art = [url for url in art if httpx.URL(url).host in ips]
    if not speaker_art:
        pytest.skip("no group has art from a speaker now")
    with art_proxy.http_client() as http:
        proxy = ArtProxy(http, lambda: ips, set)
        for url in speaker_art:
            body, content_type = proxy.fetch(url)
            assert content_type.startswith("image/") and 0 < len(body) <= art_proxy.MAX_BYTES
            print(f"art: {content_type}, {len(body)} bytes")
