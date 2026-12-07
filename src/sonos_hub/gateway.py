"""The SonosGateway protocol: the only seam between the hub and the speakers."""

from collections.abc import Callable
from typing import Protocol, runtime_checkable

from sonos_hub.model import Favorite, QueueItem, SystemState


class SpeakerUnreachable(Exception):
    def __init__(self, room_name: str) -> None:
        super().__init__(f"speaker unreachable: {room_name}")
        self.room_name = room_name


class SpeakerError(Exception):
    """The speaker answered, but with a reply the hub couldn't read."""

    def __init__(self, room_name: str) -> None:
        super().__init__(f"unreadable reply from: {room_name}")
        self.room_name = room_name


class UnknownRoom(Exception):
    """No room with this UUID is known to the gateway."""

    def __init__(self, uuid: str) -> None:
        super().__init__(f"unknown room: {uuid}")
        self.uuid = uuid


class UnknownItem(Exception):
    """No favorite with this id, or no queue entry at this index."""

    def __init__(self, item_id: str | int) -> None:
        super().__init__(f"unknown item: {item_id}")
        self.item_id = item_id


class NotSupported(Exception):
    """The speaker answered but refused the action, e.g. next or previous on a radio stream."""


@runtime_checkable
class SonosGateway(Protocol):
    """Synchronous speaker control; the API calls it via run_in_threadpool.

    `coord` is a group coordinator's UUID, `uuid` any room's UUID. Volumes are clamped to 0-100.
    Favorites, play_uri and the queue calls also take any room of a group: they act on the group,
    through its coordinator, and a coordinator that can't be reached is the room a 503 names.
    Network failures raise SpeakerUnreachable; a reply that can't be read raises SpeakerError; an
    unknown room UUID raises UnknownRoom; an unknown favorite id or out-of-range queue index raises
    UnknownItem; an action the speaker refuses in its current state raises NotSupported.
    """

    def snapshot(self, probe_down: bool = False) -> SystemState:
        """The whole house, read now.

        A speaker that has stopped answering is shown offline without being asked again, so the
        readings after commands and events stay quick. `probe_down` asks it again (at most every
        so often), so one that is back comes back online: the hub's reconcile does that.
        """

    def load(self, speakers: list[tuple[str, str]]) -> None: ...  # (uuid, ip)
    def play(self, coord: str) -> None: ...
    def pause(self, coord: str) -> None: ...
    def next(self, coord: str) -> None: ...
    def previous(self, coord: str) -> None: ...
    def set_volume(self, uuid: str, volume: int) -> None: ...
    def set_group_volume(self, coord: str, volume: int) -> None: ...
    def set_mute(self, uuid: str, muted: bool) -> None: ...
    def join(self, uuid: str, coord: str) -> None: ...
    def unjoin(self, uuid: str) -> None: ...
    def party(self) -> None:
        """Join every reachable room to one group, the music that is on if any.

        The target is the first PLAYING group whose coordinator is reachable, else the first group
        whose coordinator is. Rooms that are offline, or that fail or refuse to join, are skipped
        and left as they are, so one unplugged speaker doesn't stop the rest. Raises
        SpeakerUnreachable only when no coordinator is reachable; with no rooms at all it does
        nothing.
        """

    def favorites(self) -> list[Favorite]: ...
    def play_favorite(self, coord: str, favorite_id: str) -> None: ...
    def play_uri(self, coord: str, uri: str, title: str, radio: bool) -> None: ...
    def queue(self, coord: str) -> list[QueueItem]: ...
    def play_from_queue(self, coord: str, index: int) -> None: ...
    def remove_from_queue(self, coord: str, index: int) -> None: ...
    def move_in_queue(self, coord: str, index: int, new_index: int) -> None: ...
    def clear_queue(self, coord: str) -> None: ...
    def subscribe(self, on_change: Callable[[], None]) -> None: ...
    def close(self) -> None: ...
