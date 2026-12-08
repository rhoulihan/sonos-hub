"""Domain model: immutable snapshots of the Sonos system, all JSON-serialisable."""

from dataclasses import asdict, dataclass
from typing import Any, Literal, NamedTuple

Transport = Literal["PLAYING", "PAUSED_PLAYBACK", "STOPPED", "TRANSITIONING"]
Repeat = Literal["off", "all", "one"]  # "one": the track playing, again and again
TempoSource = Literal["deezer", "tap"]  # where a group's bpm came from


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
    # Its speakers are a stereo pair: their channel map has one the left channel, one the right.
    stereo_pair: bool = False


@dataclass(frozen=True)
class Group(_ToDict):
    """A group of rooms. Its play modes are its coordinator's, each None when it couldn't be read
    (shuffle and repeat are one reading).

    `position_s` is how far into the track it was at `position_at` (the hub's epoch seconds when
    read); both None when it couldn't be read or the source has none (line-in). `duration_s` is
    the track's length, None for a stream. `queue_position` is the queue entry playing, from 1,
    only while the queue is the source. The tempo fields are the TempoService's.
    """

    coordinator_uuid: str
    room_uuids: tuple[str, ...]
    transport: Transport
    track: Track
    group_volume: int
    shuffle: bool | None = None
    repeat: Repeat | None = None
    crossfade: bool | None = None
    sleep_remaining_s: int | None = None  # the sleep timer's time left when read; None: no timer
    position_s: int | None = None
    duration_s: int | None = None
    position_at: float | None = None
    queue_position: int | None = None
    bpm: float | None = None
    beat_phase_s: float | None = None  # where a beat falls, in the track's seconds
    tempo_source: TempoSource | None = None


@dataclass(frozen=True)
class Separated(_ToDict):
    """A stereo pair's right speaker, a room of its own again once the pair is separated: its uuid
    and the name it has now, and whether that is still the pair's (the hub couldn't rename it).
    `room` and `name` are None when the hub can't tell which speaker it is, or can't read it."""

    room: str | None = None
    name: str | None = None
    same_name: bool = False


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
    duration_s: int | None = None  # its length; None when the speaker gives none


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


class RecentPlay(NamedTuple):
    """When something in Spotify was last played (Unix seconds), by Spotify's history or the
    hub's own, for the picker's Recent."""

    played_at: float
    item: SpotifyItem


@dataclass(frozen=True)
class LineIn(_ToDict):
    """A speaker's line-in socket, as the Sonos app's line-in settings have it.

    The four autoplay fields are all None while the hub doesn't offer autoplay
    (gateway.AUTOPLAY_VERIFIED): they are not read.
    """

    name: str  # what the Sonos app calls the source, e.g. "Audio Component"
    level: int  # the source level, 1-10: higher for a quieter source
    autoplay_room_uuid: str | None  # the room it plays in when a signal comes; None: no autoplay
    autoplay_volume: int | None  # the volume autoplay sets, 0-100; None: it leaves it as it is
    autoplay_include_linked: bool | None  # autoplay plays in the rooms grouped with that room too
    autoplay_stored_volume: int | None  # the volume the speaker keeps for autoplay, used or not


Day = Literal["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
WEEK: tuple[Day, ...] = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
AlarmSourceKind = Literal["chime", "queue", "favorite", "stream", "other"]


@dataclass(frozen=True)
class AlarmSource(_ToDict):
    """What an alarm plays: "chime", the Sonos chime; "queue", its room's queue; "favorite", the
    Sonos Favorite `id`; "stream", the radio stream at `uri` (http:// or https://), as play_uri
    plays a station; "other", something the hub has no name for (set in the Sonos app), which a
    save keeps as it is. `title`: what the favorite, or the speaker's metadata, calls it."""

    kind: AlarmSourceKind
    id: str | None = None
    uri: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class Alarm(_ToDict):
    """A Sonos alarm, as the speakers keep it: the household's alarms are on every speaker, and go
    off whether the hub is running or not. Times are "HH:MM", the speakers' local time."""

    id: int | None  # None until saved
    room_uuid: str  # the room it plays in
    start: str
    days: tuple[Day, ...]  # in WEEK's order; () goes off once, the next time `start` comes
    enabled: bool
    volume: int  # 0-100
    include_linked: bool  # the rooms grouped with its room then play it too
    source: AlarmSource
    duration: str | None = None  # how long it plays; None: until it is stopped


@dataclass(frozen=True)
class AlarmList(_ToDict):
    """The household's alarms the hub can read, by start then id, and how many more it can't
    (set in the Sonos app in a way it doesn't know): those it neither shows nor changes."""

    alarms: tuple[Alarm, ...]
    unreadable: int = 0


@dataclass(frozen=True)
class RoomSettings(_ToDict):
    """A room's sound and speaker settings, as its speaker has them."""

    bass: int  # -10..10
    treble: int  # -10..10
    loudness: bool
    balance: int  # -100 (left only) .. 0 (centre) .. 100 (right only)
    status_light: bool
    buttons_locked: bool  # the touch controls on the speaker do nothing
    line_in: LineIn | None  # None: the speaker has no line-in socket
