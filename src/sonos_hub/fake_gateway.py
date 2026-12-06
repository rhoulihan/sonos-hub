"""In-memory SonosGateway for tests and SONOS_HUB_FAKE=1 (placeholder home, no network)."""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from sonos_hub.gateway import SpeakerUnreachable, UnknownItem, UnknownRoom
from sonos_hub.model import Favorite, Group, QueueItem, Room, SystemState, Track, Transport

# (uuid, name, model, ip) -- the placeholder home from the design spec.
_HOME = [
    ("RINCON_000E58A1B2C301400", "Living Room", "Play:3", "192.168.1.21"),
    ("RINCON_000E58A1B2C401400", "Den", "Play:3", "192.168.1.22"),
    ("RINCON_000E58A1B2C501400", "Kitchen", "Play:5", "192.168.1.23"),
    ("RINCON_000E58A1B2C601400", "Patio", "Connect:Amp", "192.168.1.24"),
]
_FAVORITES = [
    Favorite("FV:2/1", "Morning Jazz", None),
    Favorite("FV:2/2", "Example Radio", None),
]


def _clamp(volume: int) -> int:
    return max(0, min(100, volume))


@dataclass
class _Group:
    coordinator: str
    members: list[str]
    transport: Transport = "STOPPED"
    track: Track = field(default_factory=Track)


class FakeGateway:
    def __init__(self, seed: str = "home") -> None:
        if seed != "home":
            raise ValueError(f"unknown seed: {seed!r}")
        self.offline: set[str] = set()
        self.calls: list[tuple] = []
        self.queues: dict[str, list[QueueItem]] = {}
        self._favorites = list(_FAVORITES)
        self._rooms = {
            uuid: Room(uuid, name, model, ip, 20, False, True, (uuid,))
            for uuid, name, model, ip in _HOME
        }
        living, den, kitchen, patio = (row[0] for row in _HOME)
        self._groups = [_Group(living, [living, den, kitchen]), _Group(patio, [patio])]
        self._listeners: list[Callable[[], None]] = []
        self._lock = threading.RLock()

    # -- reads -------------------------------------------------------------

    def snapshot(self) -> SystemState:
        with self._lock:
            rooms = {u: replace(r, online=u not in self.offline) for u, r in self._rooms.items()}
            groups = tuple(
                Group(
                    coordinator_uuid=g.coordinator,
                    room_uuids=tuple(g.members),
                    transport=g.transport,
                    track=g.track,
                    group_volume=round(sum(rooms[m].volume for m in g.members) / len(g.members)),
                )
                for g in self._groups
            )
            return SystemState(rooms=rooms, groups=groups)

    def favorites(self) -> list[Favorite]:
        return list(self._favorites)

    def queue(self, coord: str) -> list[QueueItem]:
        with self._lock:
            self._check(coord)
            return [replace(item, index=i) for i, item in enumerate(self.queues.get(coord, []))]

    # -- mutations ---------------------------------------------------------

    def load(self, speakers: list[tuple[str, str]]) -> None:
        with self._mutation("load", speakers):
            for uuid, ip in speakers:
                if uuid in self._rooms:
                    self._rooms[uuid] = replace(self._rooms[uuid], ip=ip)

    def play(self, coord: str) -> None:
        with self._mutation("play", coord, rooms=(coord,)):
            self._group_of(coord).transport = "PLAYING"

    def pause(self, coord: str) -> None:
        with self._mutation("pause", coord, rooms=(coord,)):
            self._group_of(coord).transport = "PAUSED_PLAYBACK"

    def next(self, coord: str) -> None:
        with self._mutation("next", coord, rooms=(coord,)):
            pass

    def previous(self, coord: str) -> None:
        with self._mutation("previous", coord, rooms=(coord,)):
            pass

    def set_volume(self, uuid: str, volume: int) -> None:
        with self._mutation("set_volume", uuid, volume, rooms=(uuid,)):
            self._rooms[uuid] = replace(self._rooms[uuid], volume=_clamp(volume))

    def set_group_volume(self, coord: str, volume: int) -> None:
        with self._mutation("set_group_volume", coord, volume, rooms=(coord,)):
            members = self._group_of(coord).members
            current = round(sum(self._rooms[m].volume for m in members) / len(members))
            delta = _clamp(volume) - current
            for m in members:
                self._rooms[m] = replace(
                    self._rooms[m], volume=_clamp(self._rooms[m].volume + delta)
                )

    def set_mute(self, uuid: str, muted: bool) -> None:
        with self._mutation("set_mute", uuid, muted, rooms=(uuid,)):
            self._rooms[uuid] = replace(self._rooms[uuid], muted=muted)

    def join(self, uuid: str, coord: str) -> None:
        with self._mutation("join", uuid, coord, rooms=(uuid, coord)):
            target = self._group_of(coord)
            if uuid not in target.members:
                self._detach(uuid)
                target.members.append(uuid)

    def unjoin(self, uuid: str) -> None:
        with self._mutation("unjoin", uuid, rooms=(uuid,)):
            if len(self._group_of(uuid).members) > 1:
                self._detach(uuid)
                self._groups.append(_Group(uuid, [uuid]))

    def party(self) -> None:
        with self._mutation("party"):
            led = [g for g in self._groups if g.coordinator not in self.offline]
            if not led:
                if self._rooms:
                    raise SpeakerUnreachable(next(iter(self._rooms.values())).name)
                return
            target = next((g for g in led if g.transport == "PLAYING"), led[0])
            for uuid in self._rooms:
                if uuid not in self.offline and uuid not in target.members:
                    self._detach(uuid)
                    target.members.append(uuid)

    def play_favorite(self, coord: str, favorite_id: str) -> None:
        with self._mutation("play_favorite", coord, favorite_id, rooms=(coord,)):
            fav = next((f for f in self._favorites if f.id == favorite_id), None)
            if fav is None:
                raise UnknownItem(favorite_id)
            self._start(coord, Track(title=fav.title, art_url=fav.art_url))

    def play_uri(self, coord: str, uri: str, title: str, radio: bool) -> None:
        with self._mutation("play_uri", coord, uri, title, radio, rooms=(coord,)):
            track = Track(uri=uri, station=title) if radio else Track(title=title, uri=uri)
            self._start(coord, track)

    def play_from_queue(self, coord: str, index: int) -> None:
        with self._mutation("play_from_queue", coord, index, rooms=(coord,)):
            item = self._queue_items(coord, index)[index]
            self._start(coord, Track(title=item.title, artist=item.artist, art_url=item.art_url))

    def remove_from_queue(self, coord: str, index: int) -> None:
        with self._mutation("remove_from_queue", coord, index, rooms=(coord,)):
            del self._queue_items(coord, index)[index]

    def move_in_queue(self, coord: str, index: int, new_index: int) -> None:
        with self._mutation("move_in_queue", coord, index, new_index, rooms=(coord,)):
            items = self._queue_items(coord, index, new_index)
            items.insert(new_index, items.pop(index))

    def clear_queue(self, coord: str) -> None:
        with self._mutation("clear_queue", coord, rooms=(coord,)):
            self.queues[coord] = []

    # -- events ------------------------------------------------------------

    def subscribe(self, on_change: Callable[[], None]) -> None:
        self._listeners.append(on_change)

    def close(self) -> None:
        self._listeners.clear()

    # -- internals ---------------------------------------------------------

    @contextmanager
    def _mutation(self, name: str, *args: object, rooms: tuple[str, ...] = ()) -> Iterator[None]:
        """Validate rooms, apply the body under the lock, record the call, then notify."""
        with self._lock:
            self._check(*rooms)
            yield
            self.calls.append((name, *args))
        for listener in list(self._listeners):
            listener()

    def _check(self, *uuids: str) -> None:
        for uuid in uuids:
            if uuid not in self._rooms:
                raise UnknownRoom(uuid)
        for uuid in uuids:
            if uuid in self.offline:
                raise SpeakerUnreachable(self._rooms[uuid].name)

    def _queue_items(self, coord: str, *indexes: int) -> list[QueueItem]:
        """The coordinator's queue, after checking every index addresses an existing entry."""
        items = self.queues.setdefault(coord, [])
        for index in indexes:
            if not 0 <= index < len(items):
                raise UnknownItem(index)
        return items

    def _group_of(self, uuid: str) -> _Group:
        return next(g for g in self._groups if uuid in g.members)

    def _detach(self, uuid: str) -> None:
        group = self._group_of(uuid)
        group.members.remove(uuid)
        if not group.members:
            self._groups.remove(group)
        elif group.coordinator == uuid:
            group.coordinator = group.members[0]

    def _start(self, coord: str, track: Track) -> None:
        group = self._group_of(coord)
        group.track, group.transport = track, "PLAYING"
