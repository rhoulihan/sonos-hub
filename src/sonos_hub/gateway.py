"""The SonosGateway protocol: the only seam between the hub and the speakers."""

import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Literal, Protocol, get_args, runtime_checkable

from sonos_hub.model import (
    Favorite,
    QueueItem,
    Repeat,
    Room,
    RoomSettings,
    Separated,
    SystemState,
)

PlayMode = Literal["replace", "next", "end"]
# What play_spotify adds: a track, album or playlist URI as Spotify's Web API gives it. Sonos's
# ShareLink adds these on S1 (checked on the speakers); podcast episodes and shows are left out.
_SPOTIFY_URI = re.compile(r"spotify:(?:track|album|playlist):[0-9A-Za-z]+")

# RoomSettings' ranges, as the speakers' service descriptions give them; a line-in's source level
# as the Sonos app offers it.
SETTING_RANGES = {"bass": (-10, 10), "treble": (-10, 10), "balance": (-100, 100)}
SETTING_SWITCHES = ("loudness", "status_light", "buttons_locked")
LINE_IN_LEVELS = (1, 10)
# Whether the hub reads and writes a line-in's autoplay. Each autoplay action takes a Source whose
# value the Sonos app sends is undocumented (S1 speakers take any): until the owner checks the
# hub's "" against the app, autoplay is neither read (its fields are None) nor written
# (NotSupported). Offering it is then this one line.
AUTOPLAY_VERIFIED = False
AUTOPLAY_SETTINGS = ("autoplay_room_uuid", "autoplay_volume", "autoplay_include_linked")
# A sleep timer's length in minutes, as the hub offers it.
SLEEP_MINUTES = (1, 180)
# Characters in a room's name, at most, as the hub sets one.
NAME_MAX = 30


def offers_autoplay() -> bool:
    """AUTOPLAY_VERIFIED, as it is now."""
    return AUTOPLAY_VERIFIED


class SpeakerUnreachable(Exception):
    def __init__(self, room_name: str) -> None:
        super().__init__(f"speaker unreachable: {room_name}")
        self.room_name = room_name


class SpeakerError(Exception):
    """The speaker answered, but with a reply the hub couldn't read."""

    def __init__(self, room_name: str) -> None:
        super().__init__(f"unreadable reply from: {room_name}")
        self.room_name = room_name


class PartlyRenamed(SpeakerError):
    """A rename failed part way, and naming back the speakers that took the name failed too: the
    room's speakers are left with different names."""

    def __init__(self, room_name: str) -> None:
        Exception.__init__(self, f"partly renamed: {room_name}")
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


class CannotPair(NotSupported):
    """Two rooms that can't become a stereo pair, or a room that is no pair to separate: `reason`
    says why, as a sentence for the user."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def check_spotify(uris: list[str], mode: str) -> None:
    """ValueError for an unknown play mode; NotSupported unless `uris` lists one or more Spotify
    track, album or playlist URIs (spotify:<kind>:<id>). Web links, artists, podcasts and other
    services are not played. The error names a URI by its number only: a playlist's is private."""
    if mode not in get_args(PlayMode):
        raise ValueError(f"unknown play mode: {mode!r}")
    if not uris:
        raise NotSupported("no Spotify URI to play")
    for number, uri in enumerate(uris, 1):
        if not _SPOTIFY_URI.fullmatch(uri):
            raise NotSupported(
                f"item {number} of {len(uris)} is not a Spotify track, album or playlist"
            )


def check_play_mode(shuffle: object, repeat: object) -> None:
    """ValueError unless `shuffle` is True or False and `repeat` is "off", "all" or "one"."""
    _check_switch("shuffle", shuffle)
    if not isinstance(repeat, str) or repeat not in get_args(Repeat):
        raise ValueError('repeat must be "off", "all" or "one"')


def check_crossfade(on: object) -> None:
    """ValueError unless `on` is True or False."""
    _check_switch("on", on)


def check_sleep_timer(minutes: object) -> None:
    """ValueError unless `minutes` is None (no timer) or a whole number within SLEEP_MINUTES."""
    if minutes is not None:
        _check_number("minutes", minutes, *SLEEP_MINUTES)


def check_pair(state: SystemState, left: str, right: str) -> None:
    """Whether rooms `left` and `right` of `state` can become a stereo pair, as the Sonos app pairs
    them: ValueError for one room twice; UnknownRoom for a uuid that is no room; CannotPair unless
    each is one speaker, online and alone in its group, and both are of the same model."""
    if left == right:
        raise ValueError("a room can't pair with itself")
    rooms = [_room(state, left), _room(state, right)]
    for room in rooms:
        if not room.online:
            raise CannotPair(f"{room.name} is offline")
        if len(room.member_uuids) > 1 or room.stereo_pair:
            raise CannotPair(f"{room.name} already has more than one speaker")
        if not any(g.room_uuids == (room.uuid,) for g in state.groups):
            raise CannotPair(f"{room.name} is grouped with other rooms: ungroup it first")
    for room in rooms:
        if not room.model:
            raise CannotPair(f"The hub doesn't know which model {room.name} is")
    first, second = rooms
    if first.model != second.model:
        raise CannotPair(
            f"{first.name} is a {first.model} and {second.name} a {second.model}: only speakers "
            "of the same model pair"
        )


def separated_name(pair_name: str, remembered: str | None, taken: Iterable[str]) -> str:
    """The name for a stereo pair's right speaker that the separation leaves with the pair's name
    `pair_name`: `remembered`, its name before it was paired, unless a room of `taken` has it now
    (in any case); else the pair's with the first number no room has ("Living Room 2"), the
    pair's cut short to keep it within NAME_MAX characters."""
    used = {name.casefold() for name in taken}
    if remembered and remembered.casefold() not in used:
        return remembered
    number = 2
    while True:
        suffix = f" {number}"
        name = pair_name[: NAME_MAX - len(suffix)].rstrip() + suffix
        if name.casefold() not in used:
            return name
        number += 1


def check_separate(state: SystemState, uuid: str) -> None:
    """UnknownRoom unless `uuid` is a room of `state`; CannotPair unless it is a stereo pair."""
    room = _room(state, uuid)
    if not room.stereo_pair:
        raise CannotPair(f"{room.name} isn't a stereo pair")


def _room(state: SystemState, uuid: str) -> Room:
    room = state.rooms.get(uuid)
    if room is None:
        raise UnknownRoom(uuid)
    return room


def check_room_settings(changes: dict[str, Any]) -> None:
    """ValueError unless `changes` holds only RoomSettings' fields, each of its type and in
    range, with `line_in` (if any) a dict of only the LineIn fields that can be set. Then
    NotSupported for an autoplay setting while the hub doesn't offer autoplay."""
    _check_settings(changes)
    line_in = changes.get("line_in", {})
    if not offers_autoplay() and any(key in line_in for key in AUTOPLAY_SETTINGS):
        raise NotSupported("line-in autoplay is not offered yet")


def _check_settings(changes: dict[str, Any]) -> None:
    for key, value in changes.items():
        if key in SETTING_RANGES:
            _check_number(key, value, *SETTING_RANGES[key])
        elif key in SETTING_SWITCHES:
            _check_switch(key, value)
        elif key == "line_in":
            if not isinstance(value, dict):
                raise ValueError("line_in must be a dict of its settings")
            _check_line_in(value)
        else:
            raise ValueError(f"unknown room setting: {key!r}")


def _check_line_in(changes: dict[str, Any]) -> None:
    for key, value in changes.items():
        if key == "name":
            if not isinstance(value, str) or not value:
                raise ValueError("a line-in's name must be some text")
        elif key == "level":
            _check_number(key, value, *LINE_IN_LEVELS)
        elif key == "autoplay_room_uuid":
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError("autoplay_room_uuid must be a room's uuid, or None")
        elif key == "autoplay_volume":
            if value is not None:
                _check_number(key, value, 0, 100)
        elif key == "autoplay_include_linked":
            _check_switch(key, value)
        else:
            raise ValueError(f"unknown line-in setting: {key!r}")


def _check_number(key: str, value: object, low: int, high: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"{key} must be a whole number from {low} to {high}")


def _check_switch(key: str, value: object) -> None:
    if value is not True and value is not False:
        raise ValueError(f"{key} must be True or False")


@runtime_checkable
class SonosGateway(Protocol):
    """Synchronous speaker control; the API calls it via run_in_threadpool.

    `coord` is a group coordinator's UUID, `uuid` any room's UUID. Volumes are clamped to 0-100.
    Favorites, play_uri, the queue and the play mode calls also take any room of a group: they act
    on the group, through its coordinator, and a coordinator that can't be reached is the room a
    503 names.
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
    def play_spotify(self, coord: str, uris: list[str], mode: PlayMode) -> int:
        """Queue Spotify `uris` on the group in order (a playlist or album becomes its tracks);
        the number of them that went in.

        `replace` swaps them in for the queue, then plays it from the top; `next` inserts them
        after the current track while the group plays its queue, else at the front of the queue;
        `end` appends them. `next` and `end` never start or stop playback.

        URIs check_spotify refuses raise NotSupported with nothing sent. Of several URIs, one the
        speaker refuses is skipped; NotSupported only if it adds none (or refuses the only one).
        A call that fails so takes back anything the speaker added after all: the queue stays as
        it was.
        """

    def set_play_mode(self, coord: str, shuffle: bool, repeat: Repeat) -> None:
        """Set the group's shuffle and repeat, which the speakers keep as one play mode. A
        stream (radio) has neither: the speaker refuses it, NotSupported. Values check_play_mode
        refuses raise its ValueError, with nothing sent."""

    def set_crossfade(self, coord: str, on: bool) -> None:
        """Turn crossfading between the group's tracks on or off. ValueError unless `on` is a
        bool, with nothing sent."""

    def set_sleep_timer(self, coord: str, minutes: int | None) -> None:
        """Start the group's sleep timer, `minutes` (SLEEP_MINUTES) from now, in place of any
        running; None cancels it. When it runs out the group stops playing. Values
        check_sleep_timer refuses raise its ValueError, with nothing sent."""

    def rename_room(self, uuid: str, name: str) -> None:
        """Rename the room on the speakers themselves, so the Sonos app shows the new name too:
        every speaker of it (a stereo pair's partner, a home theatre's satellites) is given
        `name`, as given, and keeps its icon and configuration. A speaker that doesn't answer is
        SpeakerUnreachable, named by the room; one that refuses the name is NotSupported. The
        speakers that took the name by then are given their old one back; if that fails too, the
        room's speakers are left with different names, and it is PartlyRenamed (a SpeakerError).
        """

    def create_stereo_pair(self, left: str, right: str) -> None:
        """Make rooms `left` and `right` one stereo pair on the speakers, as the Sonos app does:
        `left` plays the left channel and `right` the right, and the pair is room `left`, under
        its name; `right` is a room no more. Checked first, on the house as it is now, by
        check_pair: its ValueError, UnknownRoom or CannotPair (a NotSupported, so a 409, with its
        reason), with nothing sent. One the speakers then refuse is CannotPair too."""

    def separate_stereo_pair(self, uuid: str, names: Mapping[str, str] | None = None) -> Separated:
        """Make stereo pair `uuid` two rooms again, each on its own. UnknownRoom or CannotPair
        (check_separate), with nothing sent; a separation the speakers refuse is CannotPair too.

        The left speaker is room `uuid` still, under the pair's name. The right one becomes a room
        under the name its speaker has. If that is the pair's name too (the pair was renamed as
        one, or the speakers leave it so), it would be a second room of that name, which the hub
        could later mistake for the first: it is renamed as rename_room renames, icon and
        configuration kept, to separated_name: `names`[its uuid], its name before it was paired,
        if no room has it now. A rename that fails leaves it the pair's name, and the separation
        stands. What became of the right speaker is the Separated returned.
        """

    def room_settings(self, uuid: str) -> RoomSettings:
        """The room's settings, read now from its own speaker (a stereo pair's visible one). Its
        `line_in` is there only if the speaker reports a line-in socket (its device description
        lists AudioIn), whatever its model."""

    def update_room_settings(self, uuid: str, changes: dict[str, Any]) -> None:
        """Change the room's settings on its speakers, so the Sonos app shows them too: any of
        RoomSettings' fields, by name, and `line_in` a dict of any of LineIn's. A stereo pair's
        two speakers both get bass, treble, loudness and the status light; balance, the touch
        controls lock and the line-in go to its visible speaker, whose balance is the pair's and
        whose lock locks both. A speaker folded in by its name (a satellite) keeps its own.

        Settings check_room_settings refuses raise its ValueError or NotSupported, and
        `line_in` for a speaker without one NotSupported, with nothing sent. The changes are sent
        one by one, and the ones sent before a failure stay.
        """

    def subscribe(self, on_change: Callable[[], None]) -> None: ...
    def close(self) -> None: ...
