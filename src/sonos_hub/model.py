"""Domain model: immutable snapshots of the Sonos system, all JSON-serialisable."""

from dataclasses import asdict, dataclass
from typing import Any, Literal

Transport = Literal["PLAYING", "PAUSED_PLAYBACK", "STOPPED", "TRANSITIONING"]


def _plain(value: Any) -> Any:
    """Convert asdict() output to JSON-safe types (tuples become lists)."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


class _ToDict:
    def to_dict(self) -> dict[str, Any]:
        return _plain(asdict(self))  # type: ignore[call-overload]


@dataclass(frozen=True)
class Track(_ToDict):
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    art_url: str | None = None
    uri: str | None = None
    station: str | None = None


@dataclass(frozen=True)
class Room(_ToDict):
    uuid: str
    name: str
    model: str
    ip: str
    volume: int
    muted: bool
    online: bool
    member_uuids: tuple[str, ...]  # includes stereo-pair partners


@dataclass(frozen=True)
class Group(_ToDict):
    coordinator_uuid: str
    room_uuids: tuple[str, ...]
    transport: Transport
    track: Track
    group_volume: int


@dataclass(frozen=True)
class SystemState(_ToDict):
    rooms: dict[str, Room]  # keyed by Sonos UUID
    groups: tuple[Group, ...]


@dataclass(frozen=True)
class Favorite(_ToDict):
    id: str
    title: str
    art_url: str | None


@dataclass(frozen=True)
class QueueItem(_ToDict):
    index: int
    title: str
    artist: str | None
    art_url: str | None


@dataclass(frozen=True)
class Station(_ToDict):
    id: int
    name: str
    url: str
    logo_url: str | None


SpotifyKind = Literal["playlist", "album", "track", "liked"]


@dataclass(frozen=True)
class SpotifyItem(_ToDict):
    """Something in Spotify to play: a playlist, album or track by its Spotify URI, or Liked
    Songs, which has no URI of its own (uri "liked")."""

    uri: str
    kind: SpotifyKind
    title: str
    subtitle: str | None  # a playlist's owner; an album's or a track's artists
    art_url: str | None
