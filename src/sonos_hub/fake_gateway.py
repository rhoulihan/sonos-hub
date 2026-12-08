"""In-memory SonosGateway for tests and SONOS_HUB_FAKE=1 (placeholder home, no network)."""

import math
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

from sonos_hub import fake_art
from sonos_hub.discovery import SpeakerInfo
from sonos_hub.gateway import (
    NotSupported,
    PlayMode,
    SpeakerUnreachable,
    UnknownItem,
    UnknownRoom,
    check_alarm,
    check_alarm_room,
    check_alarm_switch,
    check_crossfade,
    check_pair,
    check_play_mode,
    check_room_settings,
    check_separate,
    check_sleep_timer,
    check_spotify,
    nothing_to_keep,
    offers_autoplay,
    separated_name,
    unknown_favorite,
)
from sonos_hub.model import (
    WEEK,
    Alarm,
    AlarmList,
    AlarmSource,
    Favorite,
    Group,
    LineIn,
    QueueItem,
    Repeat,
    Room,
    RoomSettings,
    Separated,
    SystemState,
    Track,
    Transport,
)

# (uuid, name, model, ip) -- the placeholder home from the design spec.
_HOME = [
    ("RINCON_000E58A1B2C301400", "Living Room", "Play:3", "192.168.1.21"),
    ("RINCON_000E58A1B2C401400", "Den", "Play:3", "192.168.1.22"),
    ("RINCON_000E58A1B2C501400", "Kitchen", "Play:5", "192.168.1.23"),
    ("RINCON_000E58A1B2C601400", "Patio", "Connect:Amp", "192.168.1.24"),
]
# The favorites, and what a Spotify play shows, have placeholder covers the FAKE hub draws.
_FAVORITES = [
    Favorite("FV:2/1", "Morning Jazz", fake_art.url("sunrise")),
    Favorite("FV:2/2", "Example Radio", fake_art.url("radio")),
]
_SPOTIFY_ART = fake_art.url("record")
# The speakers whose device description lists AudioIn, as a Play:5's and a Connect:Amp's do: they
# have a line-in socket. Every room starts with these settings.
_LINE_IN_SPEAKERS = {"RINCON_000E58A1B2C501400", "RINCON_000E58A1B2C601400"}
_SETTINGS = RoomSettings(0, 0, True, 0, True, False, None)
_LINE_IN = LineIn("Audio Component", 4, None, None, False, 50)
# Placeholder alarms: a weekday favorite in the Living Room, and a weekend chime, off, on the Patio.
_ALARMS = [
    Alarm(
        1,
        _HOME[0][0],
        "07:00",
        WEEK[:5],
        True,
        20,
        False,
        AlarmSource("favorite", "FV:2/1", title="Morning Jazz"),
        "01:00",
    ),
    Alarm(2, _HOME[3][0], "08:30", WEEK[5:], False, 15, False, AlarmSource("chime"), "00:30"),
]


# The length of a track the fake plays that has none of its own: anything but a stream.
PLACEHOLDER_LENGTH_S = 215
# The artist of a favorite or Spotify item the fake plays, which carries none of its own: a song
# with a title, an artist and a URI has a tempo to look up and a beat to tap.
PLACEHOLDER_ARTIST = "Example Artist"


def _clamp(volume: int) -> int:
    return max(0, min(100, volume))


def _wake_after(delay: float, call: Callable[[], None]) -> None:
    """`call()` `delay` seconds from now, on a thread of its own that never holds the hub up."""
    timer = threading.Timer(delay, call)
    timer.daemon = True
    timer.start()


@dataclass
class _Group:
    coordinator: str
    members: list[str]
    transport: Transport = "STOPPED"
    track: Track = field(default_factory=Track)
    queue_index: int | None = None  # the queue entry playing, while the queue is the source
    shuffle: bool = False
    repeat: Repeat = "off"
    crossfade: bool = False
    sleep_ends: float | None = None  # when its sleep timer runs out, by the fake's clock
    duration_s: int | None = None  # the track's length; None for a stream
    position: float | None = None  # seconds into the track at `since`; None: nothing started
    since: float = 0.0  # when `position` was taken, by the fake's clock
    course: int = 0  # counts changes to how the position runs, so an end no longer due is known


class FakeGateway:
    """The placeholder home in memory.

    `offline` rooms raise SpeakerUnreachable; every mutation is appended to `calls` as
    (method name, *arguments). A queue belongs to a group: `queues` keeps it under the group's
    coordinator, and a queue call addressed to any room of the group acts on it. When the
    coordinator leaves, the group's queue passes to the new coordinator; a room that leaves a
    group, or joins another, has no queue of its own until it leads a group again.

    play_spotify queues one entry per URI, titled from `spotify_titles` (filled by FAKE mode's
    Spotify library), else by the URI itself. URIs in `spotify_refused` are refused as a speaker
    would: one alone is NotSupported, one of several is skipped. A favorite or Spotify play has
    PLACEHOLDER_ARTIST for its artist, and a URI, so it has a tempo and can be tapped, and a
    placeholder cover (fake_art).

    Each room's settings are kept in `settings`; Kitchen (a Play:5) and Patio (a Connect:Amp)
    have a line-in. Its autoplay is read and set only while the hub offers it, as the speakers'.

    Each group has its play modes, all off at first. A stream (radio) has no shuffle or repeat. A
    sleep timer runs by `clock`; once it has run out, the group is paused and the listeners told,
    as a speaker's event would: `wake(delay, call)` has `call()` made when it is due.

    `clock` is the wall clock (epoch seconds): a group's position runs by it while it plays, from
    0 when something starts or on next and previous, and stands while it doesn't; each reading is
    stamped with it. A track is PLACEHOLDER_LENGTH_S long, or its queue entry's length, and runs
    round to its start again, which the listeners are told when it is due (by `wake`), as a
    speaker's event would; a stream has no length. Spotify entries are queued with the
    placeholder length.

    Two rooms paired become one, the left one: the right one's speaker is kept in `_partners`,
    under the left one's uuid, until the pair is separated, and is no room meanwhile.

    The household's alarms are kept in `alarm_list`, by id, and `unreadable_alarms` counts those
    a reading leaves out; any room that isn't `offline` reads and changes them. As the speakers
    do, it refuses a second alarm for one room at one start. They are no part of the house's
    state, so a change to them tells the listeners nothing.
    """

    def __init__(
        self,
        seed: str = "home",
        clock: Callable[[], float] = time.time,
        wake: Callable[[float, Callable[[], None]], None] = _wake_after,
    ) -> None:
        if seed != "home":
            raise ValueError(f"unknown seed: {seed!r}")
        self.offline: set[str] = set()
        self.calls: list[tuple] = []
        self.queues: dict[str, list[QueueItem]] = {}  # keyed by group coordinator
        self.spotify_titles: dict[str, str] = {}  # Spotify URI -> title
        self.spotify_refused: set[str] = set()
        self._favorites = list(_FAVORITES)
        self._rooms = {
            uuid: Room(uuid, name, model, ip, 20, False, True, (uuid,))
            for uuid, name, model, ip in _HOME
        }
        self.settings = {
            uuid: replace(_SETTINGS, line_in=_LINE_IN if uuid in _LINE_IN_SPEAKERS else None)
            for uuid in self._rooms
        }
        living, den, kitchen, patio = (row[0] for row in _HOME)
        self._groups = [_Group(living, [living, den, kitchen]), _Group(patio, [patio])]
        self._partners: dict[str, Room] = {}  # a stereo pair's uuid -> its right speaker
        self.alarm_list: dict[int, Alarm] = {a.id: a for a in _ALARMS if a.id is not None}
        self._next_alarm_id = 1 + max(self.alarm_list)
        self.unreadable_alarms = 0  # alarms set in a way the hub can't read: only counted
        self._listeners: list[Callable[[], None]] = []
        self._lock = threading.RLock()
        self._clock = clock
        self._wake = wake

    # -- reads -------------------------------------------------------------

    def snapshot(self, probe_down: bool = False) -> SystemState:
        """`offline` rooms are shown offline; there is no network to probe, so `probe_down` is
        ignored. A sleep timer it finds run out is news to the listeners."""
        with self._lock:
            ran_out = self._run_sleep_timers()
            state = self._state()
        if ran_out:
            self._notify()
        return state

    def favorites(self) -> list[Favorite]:
        return list(self._favorites)

    def queue(self, coord: str) -> list[QueueItem]:
        with self._lock:
            items = self.queues.get(self._leader(coord), [])
            return [replace(item, index=i) for i, item in enumerate(items)]

    def room_settings(self, uuid: str) -> RoomSettings:
        with self._lock:
            self._check(uuid)
            settings = self.settings[uuid]
        if settings.line_in is None or offers_autoplay():
            return settings
        unread = LineIn(settings.line_in.name, settings.line_in.level, None, None, None, None)
        return replace(settings, line_in=unread)

    def discover(self, subnet: str) -> list[SpeakerInfo]:
        """Discover for FAKE mode, without the network: every speaker that answers (not
        `offline`), at its current IP, a stereo pair's right one too. `subnet` is ignored."""
        with self._lock:
            return [
                SpeakerInfo(r.uuid, r.ip, r.name, r.model)
                for r in [*self._rooms.values(), *self._partners.values()]
                if r.uuid not in self.offline
            ]

    # -- mutations ---------------------------------------------------------

    def load(self, speakers: list[tuple[str, str]]) -> None:
        with self._mutation("load", speakers):
            for uuid, ip in speakers:
                if uuid in self._rooms:
                    self._rooms[uuid] = replace(self._rooms[uuid], ip=ip)
                for pair, partner in self._partners.items():
                    if partner.uuid == uuid:
                        self._partners[pair] = replace(partner, ip=ip)

    def play(self, coord: str) -> None:
        with self._mutation("play", coord, rooms=(coord,)):
            self._set_transport(self._group_of(coord), "PLAYING", self._clock())

    def pause(self, coord: str) -> None:
        with self._mutation("pause", coord, rooms=(coord,)):
            self._set_transport(self._group_of(coord), "PAUSED_PLAYBACK", self._clock())

    def next(self, coord: str) -> None:
        with self._mutation("next", coord, rooms=(coord,)):
            self._from_the_top(self._group_of(coord))

    def previous(self, coord: str) -> None:
        with self._mutation("previous", coord, rooms=(coord,)):
            self._from_the_top(self._group_of(coord))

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

    def rename_room(self, uuid: str, name: str) -> None:
        """Both speakers of a stereo pair take the name, as the speakers' do."""
        with self._mutation("rename_room", uuid, name, rooms=(uuid,)):
            self._rooms[uuid] = replace(self._rooms[uuid], name=name)
            if uuid in self._partners:
                self._partners[uuid] = replace(self._partners[uuid], name=name)

    def update_room_settings(self, uuid: str, changes: dict[str, Any]) -> None:
        with self._mutation("update_room_settings", uuid, changes, rooms=(uuid,)):
            check_room_settings(changes)
            current = self.settings[uuid]
            line_in = current.line_in
            if "line_in" in changes:
                if line_in is None:
                    raise NotSupported("this room's speaker has no line-in")
                line_in = replace(line_in, **changes["line_in"])
                if line_in.autoplay_volume is not None:  # the speaker keeps it
                    line_in = replace(line_in, autoplay_stored_volume=line_in.autoplay_volume)
            rest = {key: value for key, value in changes.items() if key != "line_in"}
            self.settings[uuid] = replace(current, **rest, line_in=line_in)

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

    def create_stereo_pair(self, left: str, right: str) -> None:
        with self._mutation("create_stereo_pair", left, right):
            check_pair(self._state(), left, right)
            self._detach(right)  # alone in its group: the group goes, and its queue
            self._partners[left] = self._rooms.pop(right)
            self._rooms[left] = replace(
                self._rooms[left], member_uuids=(left, right), stereo_pair=True
            )

    def separate_stereo_pair(self, uuid: str, names: Mapping[str, str] | None = None) -> Separated:
        """The right speaker keeps its name, unless it is the pair's: then it is renamed, as the
        protocol says, if it is not `offline`."""
        with self._mutation("separate_stereo_pair", uuid):
            state = self._state()
            check_separate(state, uuid)  # before the speaker is tried, as the real check is
            self._check(uuid)
            partner = self._partners.pop(uuid)
            pair = self._rooms[uuid] = replace(
                self._rooms[uuid], member_uuids=(uuid,), stereo_pair=False
            )
            self._groups.append(_Group(partner.uuid, [partner.uuid]))
            separated = Separated(partner.uuid, partner.name)
            if partner.name.casefold() == pair.name.casefold():
                if partner.uuid in self.offline:
                    separated = Separated(partner.uuid, partner.name, same_name=True)
                else:
                    taken = [room.name for room in state.rooms.values()]
                    name = separated_name(pair.name, (names or {}).get(partner.uuid), taken)
                    partner = replace(partner, name=name)
                    separated = Separated(partner.uuid, name)
            self._rooms[partner.uuid] = partner
        return separated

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

    # Play modes, favorites, streams and the queue are the group's, so these go to its coordinator.

    def set_play_mode(self, coord: str, shuffle: bool, repeat: Repeat) -> None:
        with self._mutation("set_play_mode", coord, shuffle, repeat):
            check_play_mode(shuffle, repeat)
            group = self._group_of(self._leader(coord))
            if group.track.station is not None:
                raise NotSupported("a stream has no shuffle or repeat")
            group.shuffle, group.repeat = shuffle, repeat

    def set_crossfade(self, coord: str, on: bool) -> None:
        with self._mutation("set_crossfade", coord, on):
            check_crossfade(on)
            self._group_of(self._leader(coord)).crossfade = on

    def set_sleep_timer(self, coord: str, minutes: int | None) -> None:
        with self._mutation("set_sleep_timer", coord, minutes):
            check_sleep_timer(minutes)
            group = self._group_of(self._leader(coord))
            group.sleep_ends = None if minutes is None else self._clock() + minutes * 60
        if minutes is not None:
            self._wake(minutes * 60, self._sleep_timer_due)

    def play_favorite(self, coord: str, favorite_id: str) -> None:
        with self._mutation("play_favorite", coord, favorite_id):
            leader = self._leader(coord)
            fav = next((f for f in self._favorites if f.id == favorite_id), None)
            if fav is None:
                raise UnknownItem(favorite_id)
            track = Track(
                title=fav.title,
                artist=PLACEHOLDER_ARTIST,
                art_url=fav.art_url,
                uri=f"x-fake-favorite:{fav.id}",
            )
            self._start(leader, track)

    def play_uri(self, coord: str, uri: str, title: str, radio: bool) -> None:
        with self._mutation("play_uri", coord, uri, title, radio):
            track = Track(uri=uri, station=title) if radio else Track(title=title, uri=uri)
            self._start(self._leader(coord), track)

    def play_from_queue(self, coord: str, index: int) -> None:
        with self._mutation("play_from_queue", coord, index):
            leader = self._leader(coord)
            item = self._queue_items(leader, index)[index]
            track = Track(title=item.title, artist=item.artist, art_url=item.art_url)
            self._start(leader, track, queue_index=index, duration_s=item.duration_s)

    def remove_from_queue(self, coord: str, index: int) -> None:
        with self._mutation("remove_from_queue", coord, index):
            leader = self._leader(coord)
            del self._queue_items(leader, index)[index]
            group = self._group_of(leader)
            # Removing the entry playing leaves the next one playing: at the same index.
            if group.queue_index is not None and index < group.queue_index:
                group.queue_index -= 1

    def move_in_queue(self, coord: str, index: int, new_index: int) -> None:
        with self._mutation("move_in_queue", coord, index, new_index):
            leader = self._leader(coord)
            items = self._queue_items(leader, index, new_index)
            items.insert(new_index, items.pop(index))
            group = self._group_of(leader)
            playing = group.queue_index
            if playing == index:
                group.queue_index = new_index
            elif playing is not None and index < playing <= new_index:
                group.queue_index = playing - 1
            elif playing is not None and new_index <= playing < index:
                group.queue_index = playing + 1

    def clear_queue(self, coord: str) -> None:
        with self._mutation("clear_queue", coord):
            leader = self._leader(coord)
            self.queues[leader] = []
            self._group_of(leader).queue_index = None

    def play_spotify(self, coord: str, uris: list[str], mode: PlayMode) -> int:
        with self._mutation("play_spotify", coord, list(uris), mode):
            check_spotify(uris, mode)
            leader = self._leader(coord)
            added = [uri for uri in uris if uri not in self.spotify_refused]
            items = [
                QueueItem(
                    0,
                    self.spotify_titles.get(uri, uri),
                    PLACEHOLDER_ARTIST,
                    _SPOTIFY_ART,
                    PLACEHOLDER_LENGTH_S,
                )
                for uri in added
            ]
            if not items:
                raise NotSupported("the fake speaker added none of the Spotify items")
            if mode == "replace":
                self.queues[leader] = items
                track = Track(
                    title=items[0].title,
                    artist=PLACEHOLDER_ARTIST,
                    art_url=_SPOTIFY_ART,
                    uri=added[0],
                )
                self._start(leader, track, queue_index=0, duration_s=items[0].duration_s)
            elif mode == "next":
                playing = self._group_of(leader).queue_index
                at = 0 if playing is None else playing + 1
                self.queues.setdefault(leader, [])[at:at] = items
            else:
                self.queues.setdefault(leader, []).extend(items)
        return len(items)

    # -- alarms ------------------------------------------------------------

    def alarms(self) -> AlarmList:
        with self._lock:
            self._any_room()
            listed = sorted(self.alarm_list.values(), key=lambda a: (a.start, a.id))
            return AlarmList(tuple(listed), self.unreadable_alarms)

    def save_alarm(self, alarm: Alarm) -> int:
        check_alarm(alarm)
        with self._lock:
            self._any_room()
            saved = None
            if alarm.id is not None:
                saved = self.alarm_list.get(alarm.id)
                if saved is None:
                    raise UnknownItem(alarm.id)
            check_alarm_room(alarm, self._rooms, saved.room_uuid if saved else None)
            source = self._alarm_source(alarm.source, saved)
            for other in self.alarm_list.values():
                clash = (other.room_uuid, other.start) == (alarm.room_uuid, alarm.start)
                if clash and other.id != alarm.id:
                    raise NotSupported("an alarm for that room at that time is set already")
            alarm_id = self._next_alarm_id if alarm.id is None else alarm.id
            self._next_alarm_id = max(self._next_alarm_id, alarm_id + 1)
            self.alarm_list[alarm_id] = replace(alarm, id=alarm_id, source=source)
            self.calls.append(("save_alarm", alarm))
        return alarm_id

    def set_alarm_enabled(self, alarm_id: int, enabled: bool) -> None:
        check_alarm_switch(enabled)
        with self._lock:
            self._any_room()
            if alarm_id not in self.alarm_list:
                raise UnknownItem(alarm_id)
            self.alarm_list[alarm_id] = replace(self.alarm_list[alarm_id], enabled=enabled)
            self.calls.append(("set_alarm_enabled", alarm_id, enabled))

    def delete_alarm(self, alarm_id: int) -> None:
        with self._lock:
            self._any_room()
            if alarm_id not in self.alarm_list:
                raise UnknownItem(alarm_id)
            del self.alarm_list[alarm_id]
            self.calls.append(("delete_alarm", alarm_id))

    def _alarm_source(self, source: AlarmSource, saved: Alarm | None) -> AlarmSource:
        """The source as saved: a favorite with its title, "other" the alarm's own."""
        if source.kind == "favorite":
            favorite = next((f for f in self._favorites if f.id == source.id), None)
            if favorite is None:
                raise unknown_favorite(source.id or "")
            return AlarmSource("favorite", favorite.id, title=favorite.title)
        if source.kind == "other":
            if saved is None:
                raise nothing_to_keep()
            return saved.source
        return source

    def _any_room(self) -> None:
        """SpeakerUnreachable, naming the first room, unless a room is online to ask."""
        if all(uuid in self.offline for uuid in self._rooms):
            raise SpeakerUnreachable(next(iter(self._rooms.values())).name)

    # -- events ------------------------------------------------------------

    def subscribe(self, on_change: Callable[[], None]) -> None:
        self._listeners.append(on_change)

    def close(self) -> None:
        self._listeners.clear()

    # -- internals ---------------------------------------------------------

    @contextmanager
    def _mutation(self, name: str, *args: object, rooms: tuple[str, ...] = ()) -> Iterator[None]:
        """Validate rooms, apply the body under the lock, record the call, then notify. A sleep
        timer that ran out before the change did so first, and is news even if the change fails."""
        changed = False
        try:
            with self._lock:
                changed = self._run_sleep_timers()
                self._check(*rooms)
                yield
                self.calls.append((name, *args))
                changed = True
        finally:
            if changed:
                self._notify()

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def _sleep_timer_due(self) -> None:
        """A sleep timer is due to run out: pause its group, and tell the listeners, unless it was
        changed or cancelled since."""
        with self._lock:
            ran_out = self._run_sleep_timers()
        if ran_out:
            self._notify()

    def _run_sleep_timers(self) -> bool:
        """Pause each group whose sleep timer has run out, and end the timer; whether any had."""
        now = self._clock()
        ran_out = False
        for g in self._groups:
            if g.sleep_ends is not None and g.sleep_ends <= now:
                if g.transport == "PLAYING":
                    self._set_transport(g, "PAUSED_PLAYBACK", g.sleep_ends)
                g.sleep_ends, ran_out = None, True
        return ran_out

    def _state(self) -> SystemState:
        """The house as it is now; the lock held."""
        now = self._clock()
        rooms = {u: replace(r, online=u not in self.offline) for u, r in self._rooms.items()}
        groups = tuple(
            Group(
                coordinator_uuid=g.coordinator,
                room_uuids=tuple(g.members),
                transport=g.transport,
                track=g.track,
                group_volume=round(sum(rooms[m].volume for m in g.members) / len(g.members)),
                shuffle=g.shuffle,
                repeat=g.repeat,
                crossfade=g.crossfade,
                sleep_remaining_s=None if g.sleep_ends is None else math.ceil(g.sleep_ends - now),
                **self._timing(g, now),
            )
            for g in self._groups
        )
        return SystemState(rooms=rooms, groups=groups)

    @staticmethod
    def _position(g: _Group, now: float) -> float | None:
        """How far into its track group `g` is at `now`; None if it has started nothing."""
        if g.position is None:
            return None
        position = g.position + (now - g.since if g.transport == "PLAYING" else 0)
        return position % g.duration_s if g.duration_s else position

    def _timing(self, g: _Group, now: float) -> dict[str, Any]:
        """Group's position_s, position_at, duration_s and queue_position, read at `now`."""
        position = self._position(g, now)
        timing = {"queue_position": None if g.queue_index is None else g.queue_index + 1}
        if position is not None:
            timing |= {"position_s": int(position), "position_at": now, "duration_s": g.duration_s}
        return timing

    def _set_transport(self, g: _Group, transport: Transport, at: float) -> None:
        """Group `g` plays, or stops playing, from `at`: its position so far is kept."""
        g.position, g.since, g.transport = self._position(g, at), at, transport
        self._new_course(g)

    def _from_the_top(self, g: _Group) -> None:
        """Group `g`'s track starts again from its beginning (a stand-in for the next or the
        previous one), if it has one."""
        if g.position is not None:
            g.position, g.since = 0.0, self._clock()
            self._new_course(g)

    def _new_course(self, g: _Group) -> None:
        """Group `g`'s position runs another way from now: an end due before is due no more, and
        while it plays a track, its end is woken for."""
        g.course += 1
        if g.transport == "PLAYING" and g.duration_s and g.position is not None:
            left = g.duration_s - g.position
            self._wake(left, partial(self._track_end_due, g, g.course))

    def _track_end_due(self, g: _Group, course: int) -> None:
        """Group `g`'s track is due to run round to its start: tell the listeners, unless it has
        gone or its position has run another way since."""
        with self._lock:
            due = any(x is g for x in self._groups) and g.course == course
            if due:
                self._set_transport(g, g.transport, self._clock())  # wakes for the next end
        if due:
            self._notify()

    def _check(self, *uuids: str) -> None:
        for uuid in uuids:
            if uuid not in self._rooms:
                raise UnknownRoom(uuid)
        for uuid in uuids:
            if uuid in self.offline:
                raise SpeakerUnreachable(self._rooms[uuid].name)

    def _leader(self, uuid: str) -> str:
        """The coordinator of room `uuid`'s group, checked like a room a command goes to."""
        if uuid not in self._rooms:
            raise UnknownRoom(uuid)
        leader = self._group_of(uuid).coordinator
        self._check(leader)
        return leader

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
        """Take a room out of its group; the group keeps its queue, the room leaves without one."""
        group = self._group_of(uuid)
        group.members.remove(uuid)
        queue = self.queues.pop(uuid, [])
        if not group.members:
            self._groups.remove(group)
        elif group.coordinator == uuid:
            group.coordinator = group.members[0]
            self.queues[group.coordinator] = queue

    def _start(
        self,
        coord: str,
        track: Track,
        queue_index: int | None = None,
        duration_s: int | None = None,
    ) -> None:
        """Play `track` from its start: entry `queue_index` of the group's queue, or (None)
        another source. It is `duration_s` long, else PLACEHOLDER_LENGTH_S; a stream has none."""
        group = self._group_of(coord)
        group.track, group.transport, group.queue_index = track, "PLAYING", queue_index
        stream = track.station is not None
        group.duration_s = None if stream else (duration_s or PLACEHOLDER_LENGTH_S)
        group.position, group.since = 0.0, self._clock()
        self._new_course(group)
