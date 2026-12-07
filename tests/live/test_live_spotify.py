"""Silent: a public Spotify playlist is added to the end of a stopped group's queue, then exactly
the entries it added are removed in one RemoveTrackRangeFromQueue, as a Spotify replace removes
the old queue. Nothing is played. Runs only with SONOS_HUB_SPOTIFY_LIVE=1."""

import time

import pytest
from soco import SoCo

from sonos_hub import soco_library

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


def _transport(zone: SoCo) -> str:
    return zone.get_current_transport_info()["current_transport_state"]


def test_a_playlist_added_to_a_stopped_groups_queue_is_removed_exactly(spotify_live, live_gateway):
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
    before = _uris(zone)
    try:
        start = time.monotonic()
        gateway.play_spotify(coord, [PLAYLIST], "end")
        took = time.monotonic() - start
        after = _uris(zone)
        assert len(after) > len(before), "nothing was added"
        assert after[: len(before)] == before
        assert all(u and u.startswith("x-sonos-spotify:") for u in after[len(before) :])
        print(f"added {len(after) - len(before)} entries in {took:.1f} s")
    finally:
        # One range removal of exactly what was added, from just past the original entries.
        added = len(_uris(zone)) - len(before)
        if added > 0:
            soco_library.remove_range(zone, len(before) + 1, added)
    assert _uris(zone) == before
    assert _transport(zone) == "STOPPED"
