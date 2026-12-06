"""Read-only: Sonos Favorites and the queues are listed; nothing is played, queued or removed."""

import pytest

from sonos_hub.discovery import discover
from sonos_hub.model import Favorite, QueueItem
from sonos_hub.soco_gateway import SocoGateway

pytestmark = pytest.mark.live


@pytest.fixture
def gateway(live_subnet) -> SocoGateway:
    """A gateway loaded like the hub at startup, with its first snapshot taken."""
    rows = [(s.uuid, s.ip, s.name, s.model) for s in discover(live_subnet)]
    gateway = SocoGateway(1401, lambda: rows)
    gateway.load([(uuid, ip) for uuid, ip, _, _ in rows])
    gateway.snapshot()
    return gateway


def _absolute(url: str | None) -> bool:
    return url is None or url.startswith(("http://", "https://"))


def test_favorites_are_listed(gateway):
    favorites = gateway.favorites()
    assert isinstance(favorites, list)
    assert all(isinstance(f, Favorite) and f.id.startswith("FV:2/") for f in favorites)
    assert all(_absolute(f.art_url) for f in favorites)


def test_every_online_groups_queue_is_listed_from_any_of_its_rooms(gateway):
    state = gateway.snapshot()
    for group in state.groups:
        if not state.rooms[group.coordinator_uuid].online:
            continue
        items = gateway.queue(group.coordinator_uuid)
        assert all(isinstance(q, QueueItem) for q in items)
        assert [q.index for q in items] == list(range(len(items)))
        assert all(_absolute(q.art_url) for q in items)
        for member in group.room_uuids:
            assert len(gateway.queue(member)) == len(items)
