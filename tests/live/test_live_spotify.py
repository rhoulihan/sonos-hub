"""Silent: Spotify items are added to a stopped group's queue, at the end and as `next`, then
exactly the entries they added are removed in one RemoveTrackRangeFromQueue, as a Spotify replace
removes the old queue. Nothing is played. Runs only with SONOS_HUB_SPOTIFY_LIVE=1."""

import time
from collections.abc import Callable
from urllib.parse import unquote

import pytest
from soco import SoCo

from sonos_hub import soco_library
from sonos_hub.soco_gateway import SocoGateway

pytestmark = pytest.mark.live

# Spotify's editorial "Today's Top Hits": public, about 50 tracks.
PLAYLIST = "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"


def _uris(zone: SoCo) -> list[str | None]:
    """Every queue entry's URI, page by page (SoCo's get_queue sends explicit arguments)."""
    uris: list[str | None] = []
    while True:
        page = zone.get_queue(start=len(uris), max_items=100)
        uris += [item.resources[0].uri if item.resources else None for item in page]
        if not page or len(uris) >= page.total_matches:
            return uris


def _spotify_uri(entry: str | None) -> str | None:
    """The Spotify URI in a queue entry's x-sonos-spotify:spotify%3atrack%3a…?sid=… URI."""
    if not entry or not entry.startswith("x-sonos-spotify:"):
        return None
    return unquote(entry.removeprefix("x-sonos-spotify:").split("?", 1)[0])


def _transport(zone: SoCo) -> str:
    return zone.get_current_transport_info()["current_transport_state"]


def _stopped_group(live_gateway: Callable[..., SocoGateway]) -> tuple[SocoGateway, str, SoCo]:
    """A gateway, and the coordinator (uuid and SoCo) of a group that is stopped; else a skip."""
    gateway = live_gateway()
    state = gateway.snapshot()
    group = next(
        (
            g
            for g in state.groups
            if g.transport == "STOPPED" and state.rooms[g.coordinator_uuid].online
        ),
        None,
    )
    if group is None:
        pytest.skip("no stopped group: only a stopped group's queue is added to")
    coord = group.coordinator_uuid
    zone = SoCo(state.rooms[coord].ip)
    if _transport(zone) != "STOPPED":  # asked again just before: never touch a playing group
        pytest.skip("the group is no longer stopped")
    return gateway, coord, zone


def _take_back(zone: SoCo, before: list[str | None], start: int) -> None:
    """Remove, in one range removal from entry `start` (1-based) on, as many entries as the
    queue has grown by since it was `before`."""
    added = len(_uris(zone)) - len(before)
    if added > 0:
        soco_library.remove_range(zone, start, added)


def test_a_playlist_added_to_a_stopped_groups_queue_is_removed_exactly(spotify_live, live_gateway):
    gateway, coord, zone = _stopped_group(live_gateway)
    before = _uris(zone)
    try:
        start = time.monotonic()
        assert gateway.play_spotify(coord, [PLAYLIST], "end") == 1
        took = time.monotonic() - start
        after = _uris(zone)
        assert len(after) > len(before), "nothing was added"
        assert after[: len(before)] == before
        assert all(u and u.startswith("x-sonos-spotify:") for u in after[len(before) :])
        print(f"added {len(after) - len(before)} entries in {took:.1f} s")
    finally:
        _take_back(zone, before, len(before) + 1)  # just past the original entries
    assert _uris(zone) == before
    assert _transport(zone) == "STOPPED"


def test_next_on_a_stopped_group_inserts_in_order_and_is_removed_exactly(
    spotify_live, live_gateway
):
    gateway, coord, zone = _stopped_group(live_gateway)
    before = _uris(zone)
    try:  # two of the playlist's tracks, learned by adding it at the end and taking it back
        gateway.play_spotify(coord, [PLAYLIST], "end")
        tracks = [_spotify_uri(u) for u in _uris(zone)[len(before) : len(before) + 2]]
    finally:
        _take_back(zone, before, len(before) + 1)
    assert _uris(zone) == before
    assert len(tracks) == 2 and all(t and t.startswith("spotify:track:") for t in tracks)
    tracks.reverse()  # not the playlist's order: the order asked for is the one kept
    position = soco_library._next_position(zone)  # after the current entry, or the front
    try:
        assert gateway.play_spotify(coord, tracks, "next") == 2
        after = _uris(zone)
        assert len(after) == len(before) + 2
        assert [_spotify_uri(u) for u in after[position - 1 : position + 1]] == tracks
        assert after[: position - 1] + after[position + 1 :] == before
        print(f"inserted 2 tracks at entry {position} of {len(after)}")
    finally:
        _take_back(zone, before, position)
    assert _uris(zone) == before
    assert _transport(zone) == "STOPPED"
