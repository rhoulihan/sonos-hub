"""Silent: a public Spotify playlist is added to the end of a stopped group's queue, then exactly
the entries it added are removed. Nothing is played. Runs only with SONOS_HUB_SPOTIFY_LIVE=1."""

import pytest

from sonos_hub import soco_library
from sonos_hub.soco_gateway import SocoGateway

pytestmark = pytest.mark.live

# Spotify's editorial "Today's Top Hits": public, about 50 tracks.
PLAYLIST = "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"


def _entries(gateway: SocoGateway, coord: str) -> list[tuple[str, str | None]]:
    return [(q.title, q.artist) for q in gateway.queue(coord)]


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
    before = _entries(gateway, coord)
    if len(before) > soco_library.QUEUE_LIMIT - 200:
        pytest.skip("the queue is too long to list once the playlist is added")
    try:
        gateway.play_spotify(coord, [PLAYLIST], "end")
        after = _entries(gateway, coord)
        assert len(after) > len(before), "nothing was added"
        assert after[: len(before)] == before
        assert all(title for title, _ in after[len(before) :])
    finally:
        # From the end down to the original length: exactly the entries the playlist added.
        for index in range(len(gateway.queue(coord)) - 1, len(before) - 1, -1):
            gateway.remove_from_queue(coord, index)
    assert _entries(gateway, coord) == before
    now = next(g for g in gateway.snapshot().groups if g.coordinator_uuid == coord)
    assert now.transport == "STOPPED"
