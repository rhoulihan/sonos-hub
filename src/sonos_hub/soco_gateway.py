"""SocoGateway: the real speakers over SoCo, and the pure build_state() that folds raw reads."""

import logging
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any, NamedTuple, cast
from urllib.parse import urlparse

import requests
from soco import SoCo, config
from soco.exceptions import NotSupportedException, SoCoException, SoCoUPnPException
from soco.groups import ZoneGroup

from sonos_hub import soco_alarms, soco_library
from sonos_hub.gateway import (
    CannotPair,
    NotSupported,
    PartlyRenamed,
    PlayMode,
    SpeakerError,
    SpeakerUnreachable,
    StillAdding,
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
    offers_autoplay,
    separated_name,
)
from sonos_hub.log_limit import LimitedWarnings
from sonos_hub.model import (
    Alarm,
    AlarmList,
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
from sonos_hub.soco_events import EventSubscriptions

_LOG = logging.getLogger(__name__)

REQUEST_TIMEOUT = 3  # seconds per speaker request, so an unplugged speaker fails fast
# A speaker that failed is left alone by snapshots until it answers again, so an unplugged speaker
# doesn't cost every refresh a REQUEST_TIMEOUT. Only probing snapshots (the hub's reconcile) ask
# it again, once DOWN_S seconds have passed since it failed. Commands still try it.
DOWN_S = 30
# A speaker that did not answer: requests' RequestException (timeouts, refused connections, HTTP
# errors) is an OSError. Only these make a speaker down, or a command's SpeakerUnreachable; but a
# long Spotify add or queue removal that times out reading the reply is StillAdding (soco_library).
_NETWORK_ERRORS = (OSError,)
# A reply a command got that can't be read (SoCo's parsers): SpeakerError.
_UNREADABLE = (SoCoException, ET.ParseError)
# A speaker that answers but refuses the action: a UPnP fault, or HTTP 405.
_REFUSALS = (SoCoUPnPException, NotSupportedException)
# The arguments SoCo's play(), pause(), next() and previous() send.
_TRANSPORT_ARGS = [("InstanceID", 0), ("Speed", 1)]
_INSTANCE = ("InstanceID", 0)
_MASTER = ("Channel", "Master")
# The autoplay actions' Source. S1 speakers take any value and echo its first 4 characters; which
# one the Sonos app sends is not documented, so these actions are used only once the owner has
# checked "" against the app (gateway.AUTOPLAY_VERIFIED).
_AUTOPLAY_SOURCE = ("Source", "")
_DEVICE = "{urn:schemas-upnp-org:device-1-0}"
# RoomSettings sent to both speakers of a stereo pair; the rest go to its visible one only.
_PAIR_SETTINGS = ("bass", "treble", "loudness", "status_light")
# AVTransport's play modes, each a group's shuffle and repeat.
_PLAY_MODES: dict[str, tuple[bool, Repeat]] = {
    "NORMAL": (False, "off"),
    "REPEAT_ALL": (False, "all"),
    "REPEAT_ONE": (False, "one"),
    "SHUFFLE_NOREPEAT": (True, "off"),
    "SHUFFLE": (True, "all"),
    "SHUFFLE_REPEAT_ONE": (True, "one"),
}
_PLAY_MODE_OF = {modes: name for name, modes in _PLAY_MODES.items()}


@dataclass(frozen=True)
class RawSpeaker:
    """One speaker as read from the network (or the store, when it can't be reached)."""

    uuid: str
    ip: str
    name: str
    model: str
    volume: int
    muted: bool
    is_visible: bool
    online: bool
    pair_uuids: tuple[str, ...] = ()  # a stereo pair's two speakers, by its channel map
    stereo_pair: bool = False  # that channel map has a left and a right speaker


@dataclass(frozen=True)
class RawGroup:
    """One zone group, with SoCo's transport/track/media dicts read from its coordinator, its
    play modes (each None if unread), and when its track was read (epoch seconds; None if not)."""

    coordinator_uuid: str
    member_uuids: list[str]
    transport: str
    track_info: dict
    media_info: dict
    group_volume: int
    shuffle: bool | None = None
    repeat: Repeat | None = None
    crossfade: bool | None = None
    sleep_remaining_s: int | None = None
    read_at: float | None = None


def build_state(speakers: list[RawSpeaker], groups: list[RawGroup]) -> SystemState:
    """Fold raw reads into rooms and groups.

    One Room per visible speaker, a stereo pair if its channel map has a left and a right speaker.
    An invisible speaker joins the member_uuids of the visible one whose stereo pair's channel map
    names it, whatever their names. One that no channel map names (a satellite) joins the visible
    speaker in its group with its name; if no group lists it (a stereo half missing from the
    topology), the visible room with its name. A group lists only visible rooms, and a group with
    none (e.g. a BRIDGE) is dropped.
    """
    visible = {s.uuid: s for s in speakers if s.is_visible}
    invisible = {s.uuid: s for s in speakers if not s.is_visible}
    paired = {p: u for u, s in visible.items() for p in s.pair_uuids if p in invisible}
    members = {uuid: [uuid] for uuid in visible}
    state_groups = []
    for g in groups:
        room_uuids = tuple(u for u in g.member_uuids if u in visible)
        room_by_name = {visible[u].name: u for u in room_uuids}
        for uuid in g.member_uuids:
            partner = invisible.get(uuid)
            if partner is None:
                continue
            owner = paired.get(uuid) or room_by_name.get(partner.name)
            if owner is not None:
                members[owner].append(uuid)
        if room_uuids:
            transport = cast(Transport, g.transport)  # SoCo reports one of the four states
            track = _track(g.track_info, g.media_info)
            state_groups.append(
                Group(
                    g.coordinator_uuid,
                    room_uuids,
                    transport,
                    track,
                    g.group_volume,
                    g.shuffle,
                    g.repeat,
                    g.crossfade,
                    g.sleep_remaining_s,
                    **_timing(g.track_info, g.media_info, g.read_at),
                )
            )
    grouped = {u for g in groups for u in g.member_uuids}
    room_named: dict[str, str] = {}
    for u, s in visible.items():
        room_named.setdefault(s.name, u)
    for uuid, s in invisible.items():
        if uuid in grouped:
            continue
        owner = paired.get(uuid) or room_named.get(s.name)
        if owner is not None:
            members[owner].append(uuid)
    rooms = {
        u: Room(
            u,
            s.name,
            s.model,
            s.ip,
            s.volume,
            s.muted,
            s.online,
            tuple(members[u]),
            stereo_pair=s.stereo_pair,
        )
        for u, s in visible.items()
    }
    return SystemState(rooms=rooms, groups=tuple(state_groups))


def _track(track_info: dict, media_info: dict) -> Track:
    """SoCo's track/media dicts as a Track; SoCo's empty strings become None.

    SoCo already makes album_art absolute (http://<coordinator>:1400/getaa?...).
    """
    return Track(
        title=track_info.get("title") or None,
        artist=track_info.get("artist") or None,
        album=track_info.get("album") or None,
        art_url=track_info.get("album_art") or None,
        uri=track_info.get("uri") or None,
        station=_station(media_info),
    )


def _station(media_info: dict) -> str | None:
    """A stream's name. SoCo's channel is set for any titled source, so ignore it for the queue."""
    if not media_info.get("uri") or _plays_the_queue(media_info):
        return None
    return media_info.get("channel") or None


def _plays_the_queue(media_info: dict) -> bool:
    return (media_info.get("uri") or "").startswith("x-rincon-queue:")


def _timing(track_info: dict, media_info: dict, read_at: float | None) -> dict[str, Any]:
    """A group's position_s and position_at, duration_s and queue_position (Group's fields).

    The length and the queue entry count only while the queue is the source: a stream's length
    reads 0:00:00, so None, and its track number is no place in the queue.
    """
    position = soco_library.parse_hms(track_info.get("position"))
    duration, entry = None, 0
    if _plays_the_queue(media_info):
        duration = soco_library.parse_hms(track_info.get("duration"))
        number = track_info.get("playlist_position") or ""
        entry = int(number) if number.isascii() and number.isdigit() else 0
    return {
        "position_s": position,
        "position_at": read_at if position is not None else None,
        "duration_s": duration or None,
        "queue_position": entry or None,
    }


# -- topology ----------------------------------------------------------------


@dataclass(frozen=True)
class TopologyMember:
    uuid: str
    ip: str
    name: str
    is_visible: bool
    pair_uuids: tuple[str, ...] = ()  # a stereo pair's two speakers, by its channel map
    stereo_pair: bool = False  # that channel map has a left and a right speaker


@dataclass(frozen=True)
class TopologyGroup:
    coordinator_uuid: str
    members: tuple[TopologyMember, ...]


def parse_zone_group_state(xml: str) -> list[TopologyGroup]:
    """Every zone group in a ZoneGroupState payload, sorted by UUID so equal topologies match.

    Satellites (home-theatre surrounds) count as invisible members of their group. Each speaker
    of a stereo pair has the pair's ChannelMapSet, "<uuid>:LF,LF;<uuid>:RF,RF": its pair_uuids,
    and a stereo pair. A Sub bonded to a speaker is in its ChannelMapSet too ("...;<uuid>:SW,SW"),
    so a speaker with one has pair_uuids, but is a stereo pair only if two speakers of the map
    play left and right. A home theatre's HTSatChanMapSet is not read: its satellites go by their
    name.
    """
    groups = []
    for group in ET.fromstring(xml).iter("ZoneGroup"):
        members = [
            TopologyMember(
                m.attrib["UUID"],
                urlparse(m.attrib["Location"]).hostname or "",
                m.get("ZoneName", ""),
                m.tag == "ZoneGroupMember" and m.get("Invisible") != "1",
                *_channel_map(m.get("ChannelMapSet", "")),
            )
            for m in group.iter()
            if m.tag in ("ZoneGroupMember", "Satellite")
        ]
        members.sort(key=lambda m: m.uuid)
        groups.append(TopologyGroup(group.attrib["Coordinator"], tuple(members)))
    return sorted(groups, key=lambda g: g.coordinator_uuid)


def _channel_map(value: str) -> tuple[tuple[str, ...], bool]:
    """A ChannelMapSet's speakers, and whether one plays the left channel and one the right."""
    entries = [entry.split(":", 1) for entry in value.split(";") if entry]
    channels = {entry[1] for entry in entries if len(entry) == 2}
    return tuple(entry[0] for entry in entries), {"LF,LF", "RF,RF"} <= channels


# -- gateway -----------------------------------------------------------------


class ZoneAttributes(NamedTuple):
    """A speaker's name, room icon and configuration, as DeviceProperties has them."""

    name: str
    icon: str
    configuration: str


class _Target(NamedTuple):
    """Where a command for a room goes."""

    name: str
    ip: str


class SocoGateway:
    """The real speakers over local UPnP/SOAP on port 1400.

    `known_speakers` returns the store's (uuid, ip, name, model) rows: a speaker that can't be
    reached still appears, offline, with its cached name, model and IP.

    Commands go to a room's address in the latest snapshot, whose topology has the current IP;
    before the first snapshot, or after load(), to the loaded address.

    A speaker that fails is down until it answers again: snapshots show it offline without
    asking it, except probing ones (`probe_down`), which ask it again once DOWN_S seconds (by
    `clock`) have passed since it failed; commands still try it. Once subscribed, each snapshot
    keeps the online rooms' UPnP event subscriptions alive. load() drops them for the next
    snapshot to renew, and forgets which speakers were down.
    """

    def __init__(
        self,
        event_port: int,
        known_speakers: Callable[[], list[tuple[str, str, str, str]]],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        config.REQUEST_TIMEOUT = REQUEST_TIMEOUT
        self._known_speakers = known_speakers
        self._lock = threading.Lock()
        self._loaded: dict[str, str] = {}  # uuid -> ip
        self._generation = 0  # counts load()s, so a snapshot begun before one is not kept
        self._latest: SystemState | None = None
        # Every speaker in the latest snapshot, by uuid: stereo partners and satellites too.
        self._speakers: dict[str, RawSpeaker] = {}
        self._down = _DownSpeakers(clock)
        self._warnings = LimitedWarnings(_LOG, clock)
        self._events = EventSubscriptions(event_port, clock)
        self._renaming = threading.Lock()  # one rename at a time, so a pair's never interleave
        self._line_in: dict[str, bool] = {}  # speaker uuid -> whether it has a line-in socket

    def load(self, speakers: list[tuple[str, str]]) -> None:
        with self._lock:
            self._loaded = dict(speakers)
            self._generation += 1
            self._latest = None  # a Discover's addresses are newer than the last snapshot's
            self._speakers = {}
        self._down.clear()  # a Discover has just heard from the speakers
        self._events.reset()

    def snapshot(self, probe_down: bool = False) -> SystemState:
        with self._lock:
            ips = list(self._loaded.values())
            generation = self._generation
        reading = _Reading(self._known_speakers(), self._down, self._warnings, probe_down)
        speakers, groups = reading.read(ips)
        state = build_state(speakers, groups)
        with self._lock:
            current = generation == self._generation  # else a load() came in while this one read
            if current:
                self._latest = state
                self._speakers = {s.uuid: s for s in speakers}
        if current:
            try:
                self._events.sync(state)
            except Exception:  # noqa: BLE001 -- subscription trouble must never fail a snapshot
                _LOG.exception("event subscriptions not updated; retrying at the next snapshot")
        return state

    def subscribe(self, on_change: Callable[[], None]) -> None:
        """Call `on_change()`, on SoCo's listener thread, for every event from an online room.

        The subscriptions are made by the next snapshot, and remade by later ones when lost.
        """
        self._events.start(on_change)

    def close(self) -> None:
        """Unsubscribe every event subscription and stop SoCo's event listener."""
        self._events.close()

    # -- commands ----------------------------------------------------------
    # Transport goes straight to avTransport with SoCo's own arguments. SoCo's play() & co. first
    # check is_coordinator, which looks up the household and topology with argument-less calls:
    # each fetches a service description with a fixed 10 s timeout, not REQUEST_TIMEOUT.

    def play(self, coord: str) -> None:
        self._send(coord, lambda zone: zone.avTransport.Play(_TRANSPORT_ARGS))

    def pause(self, coord: str) -> None:
        self._send(coord, lambda zone: zone.avTransport.Pause(_TRANSPORT_ARGS))

    def next(self, coord: str) -> None:
        self._send(coord, lambda zone: zone.avTransport.Next(_TRANSPORT_ARGS))

    def previous(self, coord: str) -> None:
        self._send(coord, lambda zone: zone.avTransport.Previous(_TRANSPORT_ARGS))

    def set_volume(self, uuid: str, volume: int) -> None:
        self._send(uuid, lambda zone: setattr(zone, "volume", volume))

    def set_group_volume(self, coord: str, volume: int) -> None:
        self._send(coord, lambda zone: setattr(ZoneGroup(coord, zone), "volume", volume))

    def set_mute(self, uuid: str, muted: bool) -> None:
        self._send(uuid, lambda zone: setattr(zone, "mute", muted))

    # Play modes are the group's, so they go to its coordinator, whichever room they are addressed
    # to; checked before it is contacted (_send takes a ValueError for an unreadable reply).

    def set_play_mode(self, coord: str, shuffle: bool, repeat: Repeat) -> None:
        """A stream (radio) has no shuffle or repeat: NotSupported, with nothing sent, if the
        latest snapshot has the group playing one."""
        check_play_mode(shuffle, repeat)
        mode = _PLAY_MODE_OF[(shuffle, repeat)]
        if self._plays_a_stream(coord):
            raise NotSupported("a stream has no shuffle or repeat")
        self._to_group(
            coord, lambda zone, _: zone.avTransport.SetPlayMode([_INSTANCE, ("NewPlayMode", mode)])
        )

    def set_crossfade(self, coord: str, on: bool) -> None:
        check_crossfade(on)
        self._to_group(
            coord,
            lambda zone, _: zone.avTransport.SetCrossfadeMode(
                [_INSTANCE, ("CrossfadeMode", _bit(on))]
            ),
        )

    def set_sleep_timer(self, coord: str, minutes: int | None) -> None:
        check_sleep_timer(minutes)
        # "HH:MM:SS", as SoCo's set_sleep_timer sends it; "" cancels it.
        length = "" if minutes is None else f"{minutes // 60:02d}:{minutes % 60:02d}:00"
        self._to_group(
            coord,
            lambda zone, _: zone.avTransport.ConfigureSleepTimer(
                [_INSTANCE, ("NewSleepTimerDuration", length)]
            ),
        )

    def join(self, uuid: str, coord: str) -> None:
        self._target(uuid)  # an unknown member fails before anything is sent
        # SoCo's join() needs the coordinator's uid; fetching it here names the right room if
        # the coordinator doesn't answer.
        master_uid, master = self._send(coord, lambda zone: (zone.uid, zone))
        if master_uid != coord:  # its address now belongs to another speaker
            raise SpeakerUnreachable(self._target(coord).name)
        self._send(uuid, lambda zone: zone.join(master))

    def unjoin(self, uuid: str) -> None:
        self._send(uuid, lambda zone: zone.unjoin())

    # Stereo pairs go to the left speaker, through DeviceProperties with explicit arguments, as
    # SoCo's create_stereo_pair and separate_stereo_pair send them. They change the topology, so
    # they are checked on a fresh snapshot, as party() is.

    def create_stereo_pair(self, left: str, right: str) -> None:
        check_pair(self.snapshot(), left, right)
        channels = [("ChannelMapSet", f"{left}:LF,LF;{right}:RF,RF")]
        try:
            self._send(left, lambda zone: zone.deviceProperties.AddBondedZones(channels))
        except NotSupported as e:
            raise CannotPair("The speakers refused to pair") from e

    def separate_stereo_pair(self, uuid: str, names: Mapping[str, str] | None = None) -> Separated:
        """SonosGateway.separate_stereo_pair. The right speaker is the other one its channel map
        names; a pair with a Sub names two others, and then neither is renamed."""
        state = self.snapshot()
        check_separate(state, uuid)
        pair = state.rooms[uuid]
        with self._lock:
            known = self._speakers
        own = known.get(uuid)
        others = [u for u in (own.pair_uuids if own is not None else ()) if u != uuid]
        unbond = [("ChannelMapSet", ""), ("KeepGrouped", "0")]
        try:
            self._send(uuid, lambda zone: zone.deviceProperties.RemoveBondedZones(unbond))
        except NotSupported as e:
            raise CannotPair("The speakers refused to separate") from e
        if len(others) != 1:
            return Separated()
        (right,) = others
        target = _Target(pair.name, known[right].ip if right in known else "")
        taken = [room.name for room in state.rooms.values()]
        remembered = (names or {}).get(right)
        return self._name_separated(target, right, pair.name, remembered, taken)

    def _name_separated(
        self, target: _Target, right: str, pair_name: str, remembered: str | None, taken: list[str]
    ) -> Separated:
        """Read the name of the separated pair's right speaker, at `target`; if it is the pair's,
        give it separated_name's, keeping its icon and configuration, as rename_room does."""
        failures = (SpeakerUnreachable, SpeakerError, NotSupported)
        with self._renaming:
            try:
                before = self._send_to(target, _zone_attributes)
            except failures as e:
                _LOG.warning(
                    "%s: separated, its right speaker's name not read", pair_name, exc_info=e
                )
                return Separated(right)
            if before.name.casefold() != pair_name.casefold():
                return Separated(right, before.name)
            name = separated_name(pair_name, remembered, taken)
            try:
                self._send_to(target, partial(_set_zone_attributes, before._replace(name=name)))
            except failures as e:
                _LOG.warning(
                    "%s: separated, its right speaker kept the stereo pair's name",
                    pair_name,
                    exc_info=e,
                )
                return Separated(right, before.name, same_name=True)
        return Separated(right, name)

    def rename_room(self, uuid: str, name: str) -> None:
        """SonosGateway.rename_room, through DeviceProperties with explicit arguments.

        Every speaker of the room is read before any is renamed, so one that doesn't answer stops
        the rename before it starts. The room's stereo partner is renamed whatever its name. One
        folded in by its name (a satellite) whose name now differs from the room's own speaker's
        was renamed since the hub last read the house: it is no longer the room's, and is left
        alone.

        One that fails after others took the name has those named back; any that can't be is
        PartlyRenamed. Renames go one at a time.
        """
        with self._renaming:
            speakers = self._speakers_of(uuid)
            attributes = [self._send_to(target, _zone_attributes) for target, _ in speakers]
            own = attributes[0].name
            members = [
                (target, before)
                for (target, paired), before in zip(speakers, attributes, strict=True)
                if paired or before.name == own
            ]
            if len(members) < len(speakers):
                _LOG.info("renaming %s: left a speaker named otherwise alone", speakers[0][0].name)
            renamed: list[tuple[_Target, ZoneAttributes]] = []
            try:
                for target, before in members:
                    self._send_to(target, partial(_set_zone_attributes, before._replace(name=name)))
                    renamed.append((target, before))
            except (SpeakerUnreachable, SpeakerError, NotSupported) as failure:
                self._name_back(renamed, failure)
                raise

    def _name_back(self, renamed: list[tuple[_Target, ZoneAttributes]], failure: Exception) -> None:
        """Give each speaker of `renamed` its name `before` again, last first. PartlyRenamed
        (from `failure`) if any of them can't be."""
        stuck = None
        for target, before in reversed(renamed):
            try:
                self._send_to(target, partial(_set_zone_attributes, before))
            except (SpeakerUnreachable, SpeakerError, NotSupported) as e:
                _LOG.warning("%s: a speaker kept the new name", target.name, exc_info=e)
                stuck = target.name
        if stuck is not None:
            raise PartlyRenamed(stuck) from failure

    def _speakers_of(self, uuid: str) -> list[tuple[_Target, bool]]:
        """Where each speaker of room `uuid` is, all under the room's name: the room's own first,
        then its stereo partner and satellites. With each, whether it is surely the room's: its
        own speaker, or one its channel map names (not one folded in by its name). A snapshot
        knows them, so before the first snapshot one is read now."""
        target = self._target(uuid)  # UnknownRoom before anything is sent
        with self._lock:
            latest = self._latest
        if latest is None:
            self.snapshot()
            target = self._target(uuid)
        with self._lock:
            latest, known = self._latest, self._speakers
        room = latest.rooms.get(uuid) if latest is not None else None
        own = known.get(uuid)
        pair = own.pair_uuids if own is not None else ()
        speakers = [(target, True)]
        for member in room.member_uuids if room is not None else ():
            if member != uuid:
                ip = known[member].ip if member in known else ""
                speakers.append((_Target(target.name, ip), member in pair))
        return speakers

    # -- room settings -----------------------------------------------------------

    def room_settings(self, uuid: str) -> RoomSettings:
        target = self._target(uuid)  # UnknownRoom before anything is sent
        line_in = self._has_line_in(uuid, target)
        return self._send_to(target, partial(_read_settings, line_in, offers_autoplay()))

    def update_room_settings(self, uuid: str, changes: dict[str, Any]) -> None:
        """SonosGateway.update_room_settings, with explicit arguments. A stereo partner is the
        room's by its channel map: one folded in by its name (a satellite) is left alone."""
        check_room_settings(changes)
        if not changes:
            self._target(uuid)  # UnknownRoom all the same
            return
        speakers = self._speakers_of(uuid)
        own = speakers[0][0]
        if "line_in" in changes and not self._has_line_in(uuid, own):
            raise NotSupported("this room's speaker has no line-in")
        self._send_to(own, partial(_write_settings, changes))
        shared = {key: changes[key] for key in _PAIR_SETTINGS if key in changes}
        for target, paired in speakers[1:]:
            if paired and shared:
                self._send_to(target, partial(_write_settings, shared))

    def _has_line_in(self, uuid: str, target: _Target) -> bool:
        """Whether speaker `uuid`, at `target`, has a line-in socket: read once, from its device
        description."""
        with self._lock:
            known = self._line_in.get(uuid)
        if known is None:
            known = self._send_to(target, _lists_line_in)
            with self._lock:
                self._line_in[uuid] = known
        return known

    def party(self) -> None:
        """SonosGateway.party, on a fresh snapshot.

        Rooms are joined one by one with SoCo's join() rather than partymode(), which also
        re-joins rooms already in the group and stops at the first speaker that is down.
        """
        state = self.snapshot()
        online = {uuid for uuid, room in state.rooms.items() if room.online}
        led = [g for g in state.groups if g.coordinator_uuid in online]
        if not led:
            if state.rooms:
                raise SpeakerUnreachable(next(iter(state.rooms.values())).name)
            return
        master = next((g for g in led if g.transport == "PLAYING"), led[0])
        for uuid, room in state.rooms.items():
            if uuid in online and uuid not in master.room_uuids:
                try:
                    self.join(uuid, master.coordinator_uuid)
                except (SpeakerUnreachable, SpeakerError, NotSupported) as e:  # as if offline
                    _LOG.warning("party: skipped %s", room.name, exc_info=e)

    # -- favorites, streams and the queue (soco_library does the SoCo side) -----------------
    # They belong to a group, so they go to its coordinator, whichever room they are addressed to.

    def favorites(self) -> list[Favorite]:
        """The household's favorites, from the first online room that answers."""
        return self._from_any_room(soco_library.favorites, [])

    def play_favorite(self, coord: str, favorite_id: str) -> None:
        self._to_group(coord, lambda zone, c: soco_library.play_favorite(zone, c, favorite_id))

    def play_uri(self, coord: str, uri: str, title: str, radio: bool) -> None:
        self._to_group(coord, lambda zone, _: soco_library.play_uri(zone, uri, title, radio))

    def queue(self, coord: str) -> list[QueueItem]:
        return self._to_group(coord, lambda zone, _: soco_library.queue(zone))

    def play_from_queue(self, coord: str, index: int) -> None:
        self._to_group(coord, lambda zone, c: soco_library.play_from_queue(zone, c, index))

    def remove_from_queue(self, coord: str, index: int) -> None:
        self._to_group(coord, lambda zone, _: soco_library.remove_from_queue(zone, index))

    def move_in_queue(self, coord: str, index: int, new_index: int) -> None:
        self._to_group(coord, lambda zone, _: soco_library.move_in_queue(zone, index, new_index))

    def clear_queue(self, coord: str) -> None:
        self._to_group(coord, lambda zone, _: soco_library.clear_queue(zone))

    def play_spotify(self, coord: str, uris: list[str], mode: PlayMode) -> int:
        # Checked before the coordinator is contacted: _send takes a NotSupported for its answer.
        check_spotify(uris, mode)
        return self._to_group(coord, lambda zone, c: soco_library.play_spotify(zone, c, uris, mode))

    # -- alarms (soco_alarms does the SoCo side) ------------------------------------------------
    # The household's alarms are on every speaker: any room will do. A change goes to one room
    # only, never to another after a failure: the first may have made it all the same.

    def alarms(self) -> AlarmList:
        """SonosGateway.alarms. One the hub can't read is logged, by its id only (what else it
        holds may be private), at most every so often."""
        readable, unreadable = self._from_any_room(soco_alarms.alarms, ([], []))
        for alarm_id in unreadable:
            shown = alarm_id if alarm_id.isascii() and alarm_id.isdigit() else "?"
            self._warnings.warning(
                f"alarm {shown}",
                "unreadable",
                "alarm %s is set in a way the hub can't read: it is not shown",
                shown,
            )
        return AlarmList(tuple(readable), len(unreadable))

    def save_alarm(self, alarm: Alarm) -> int:
        check_alarm(alarm)  # before any speaker is contacted
        rooms = list(self._latest_state().rooms)
        asked = self._asked_rooms()
        if not asked:  # no speaker, so no room for it: InvalidAlarm
            check_alarm_room(alarm, rooms, None)
        return self._send(asked[0], lambda zone: soco_alarms.save_alarm(zone, alarm, rooms))

    def set_alarm_enabled(self, alarm_id: int, enabled: bool) -> None:
        check_alarm_switch(enabled)
        self._send(
            self._alarm_room(alarm_id),
            lambda zone: soco_alarms.set_alarm_enabled(zone, alarm_id, enabled),
        )

    def delete_alarm(self, alarm_id: int) -> None:
        self._send(
            self._alarm_room(alarm_id), lambda zone: soco_alarms.delete_alarm(zone, alarm_id)
        )

    def _alarm_room(self, alarm_id: int) -> str:
        """The room a change to alarm `alarm_id` goes to: the first of _asked_rooms. With none,
        there is no speaker, so no such alarm: UnknownItem."""
        asked = self._asked_rooms()
        if not asked:
            raise UnknownItem(alarm_id)
        return asked[0]

    def _latest_state(self) -> SystemState:
        """The latest snapshot; one read now if there is none yet."""
        with self._lock:
            latest = self._latest
        return latest if latest is not None else self.snapshot()

    def _asked_rooms(self) -> list[str]:
        """The rooms to ask for what every speaker has (favorites, alarms), in turn: the online
        ones, by the latest snapshot. With none online, one room, so the 503 is quick and names
        it; before the first snapshot, the loaded speakers."""
        with self._lock:
            latest, loaded = self._latest, list(self._loaded)
        if latest is None:
            return loaded
        return [u for u, r in latest.rooms.items() if r.online] or list(latest.rooms)[:1]

    def _from_any_room[T](self, read: Callable[[SoCo], T], nothing: T) -> T:
        """`read` from the first of _asked_rooms that answers; `nothing` if there is no room."""
        failure = None
        for uuid in self._asked_rooms():
            try:
                return self._send(uuid, read)
            except SpeakerUnreachable as e:
                failure = failure or e
        if failure is not None:
            raise failure
        return nothing

    def _plays_a_stream(self, uuid: str) -> bool:
        """Whether room `uuid`'s group plays a stream, by the latest snapshot; UnknownRoom if it
        is no room."""
        self._target(uuid)
        with self._lock:
            latest = self._latest
        groups = latest.groups if latest is not None else ()
        group = next((g for g in groups if uuid in g.room_uuids), None)
        return group is not None and group.track.station is not None

    def _to_group[T](self, uuid: str, command: Callable[[SoCo, str], T]) -> T:
        """`command(SoCo(coordinator ip), coordinator uuid)` for room `uuid`'s group.

        The group is the latest snapshot's; before the first, the room is taken to lead its own.
        """
        self._target(uuid)  # UnknownRoom before anything is sent
        with self._lock:
            latest = self._latest
        groups = latest.groups if latest is not None else ()
        leader = next((g.coordinator_uuid for g in groups if uuid in g.room_uuids), uuid)
        return self._send(leader, lambda zone: command(zone, leader))

    def _send[T](self, uuid: str, command: Callable[[SoCo], T]) -> T:
        """`command(SoCo(ip))` for room `uuid`, with the speaker's failures as gateway errors."""
        return self._send_to(self._target(uuid), command)

    def _send_to[T](self, target: _Target, command: Callable[[SoCo], T]) -> T:
        """`command(SoCo(target.ip))`, its failures as gateway errors naming `target.name`.

        It is sent even to a speaker that is down; the outcome updates whether it is.
        """
        if not target.ip:
            raise SpeakerUnreachable(target.name)
        try:
            with _speaker_errors(target.name, self._warnings):
                result = command(SoCo(target.ip))
        except SpeakerUnreachable:
            self._down.failed(target.ip)
            raise
        except (SpeakerError, NotSupported, StillAdding):
            self._down.answered(target.ip)  # it answered, if not as hoped (or not yet)
            raise
        self._down.answered(target.ip)
        return result

    def _target(self, uuid: str) -> _Target:
        """The room's name and address; UnknownRoom if `uuid` is not a room."""
        with self._lock:
            latest, loaded = self._latest, self._loaded
        if latest is not None:
            room = latest.rooms.get(uuid)
            if room is None:
                raise UnknownRoom(uuid)
            return _Target(room.name, room.ip)
        if uuid not in loaded:
            raise UnknownRoom(uuid)
        names = {row[0]: row[2] for row in self._known_speakers()}
        return _Target(names.get(uuid, uuid), loaded[uuid])


class _DownSpeakers:
    """Addresses that failed and have not answered since.

    A snapshot leaves them alone; a probing one asks each again from DOWN_S seconds after its
    last failure.
    """

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._until: dict[str, float] = {}  # ip -> when a probe may try it again

    def skips(self, ip: str, probe_down: bool) -> bool:
        with self._lock:
            until = self._until.get(ip)
        return until is not None and (not probe_down or until > self._clock())

    def failed(self, ip: str) -> None:
        with self._lock:
            self._until[ip] = self._clock() + DOWN_S

    def answered(self, ip: str) -> None:
        with self._lock:
            self._until.pop(ip, None)

    def clear(self) -> None:
        with self._lock:
            self._until.clear()


class _Reading:
    """The network reads behind one snapshot.

    A speaker that is down is not asked, unless `probe_down` and its DOWN_S are over; one that
    does not answer becomes down. So an unreachable speaker costs a probing reading one
    REQUEST_TIMEOUT, and the others none. A speaker whose reply can't be read answered all the
    same: its room stays online, with what could not be read left unknown.
    """

    def __init__(
        self,
        known_rows: list[tuple[str, str, str, str]],
        down: _DownSpeakers,
        warnings: LimitedWarnings,
        probe_down: bool,
    ) -> None:
        self._known = {uuid: (ip, name, model) for uuid, ip, name, model in known_rows}
        self._names = {ip: name for ip, name, _ in self._known.values()}
        self._down = down
        self._warnings = warnings
        self._probe_down = probe_down

    def read(self, loaded_ips: list[str]) -> tuple[list[RawSpeaker], list[RawGroup]]:
        topology = self._topology(loaded_ips)
        speakers: list[RawSpeaker] = []
        groups: list[RawGroup] = []
        for group in topology:
            if any(m.is_visible for m in group.members):  # a BRIDGE's group holds no room
                groups.append(self._group(group))
                speakers += [self._speaker(m) for m in group.members]
        unseen_speakers, unseen_groups = self._unseen(topology)
        return speakers + unseen_speakers, groups + unseen_groups

    def _topology(self, ips: list[str]) -> list[TopologyGroup]:
        """The zone groups, from the first loaded speaker that answers; [] if none does."""
        for ip in ips:
            groups = self._attempt(self._names.get(ip, ip), ip, _read_topology)
            if groups is not None:
                return groups
        return []

    def _group(self, group: TopologyGroup) -> RawGroup:
        leader = next((m for m in group.members if m.uuid == group.coordinator_uuid), None)
        name, ip = (leader.name, leader.ip) if leader else (group.coordinator_uuid, None)
        reading = self._attempt(name, ip, _read_group, group.coordinator_uuid)
        transport, track_info, media_info, volume, read_at = reading or (*_idle(), None)
        # Reads of their own, so one the speaker refuses or garbles leaves only its own unknown.
        shuffle, repeat = self._attempt(name, ip, _read_play_mode) or (None, None)
        crossfade = self._attempt(name, ip, _read_crossfade)
        sleep_remaining_s = self._attempt(name, ip, _read_sleep_timer)
        member_uuids = [m.uuid for m in group.members]
        return RawGroup(
            group.coordinator_uuid,
            member_uuids,
            transport,
            track_info,
            media_info,
            volume,
            shuffle,
            repeat,
            crossfade,
            sleep_remaining_s,
            read_at,
        )

    def _speaker(self, m: TopologyMember) -> RawSpeaker:
        cached_model = self._known.get(m.uuid, ("", "", ""))[2]
        pair = {"pair_uuids": m.pair_uuids, "stereo_pair": m.stereo_pair}
        if not m.is_visible:  # only folded into its partner's room, so never read
            return RawSpeaker(m.uuid, m.ip, m.name, cached_model, 0, False, False, True, **pair)
        reading = self._attempt(m.name, m.ip, _read_speaker, unreadable=(0, False, cached_model))
        if reading is None:
            return _offline(m.uuid, m.ip, m.name, cached_model, is_visible=True, **pair)
        volume, muted, model = reading
        return RawSpeaker(m.uuid, m.ip, m.name, model, volume, muted, True, True, **pair)

    def _unseen(self, topology: list[TopologyGroup]) -> tuple[list[RawSpeaker], list[RawGroup]]:
        """Known speakers missing from the topology, all offline.

        One a visible topology member's channel map names, or named like one (an unplugged
        stereo half), is passed on as invisible, so build_state folds it into that room. The rest
        become rooms, each in a group of its own; their visibility is unknown, so same-named ones
        (a stereo pair) fold into one room under the lowest UUID.
        """
        visible = [m for group in topology for m in group.members if m.is_visible]
        seen = {m.uuid for group in topology for m in group.members}
        shown = {m.name for m in visible}
        paired = {p for m in visible for p in m.pair_uuids}
        speakers: list[RawSpeaker] = []
        rooms: dict[str, list[str]] = {}
        for uuid, (ip, name, model) in self._known.items():
            if uuid in seen:
                continue
            if uuid in paired or name in shown:
                speakers.append(_offline(uuid, ip, name, model, is_visible=False))
            else:
                rooms.setdefault(name, []).append(uuid)
        groups = []
        for name, uuids in rooms.items():
            for uuid in uuids:
                ip, _, model = self._known[uuid]
                speakers.append(_offline(uuid, ip, name, model, is_visible=uuid == uuids[0]))
            groups.append(RawGroup(uuids[0], uuids, *_idle()))
        return speakers, groups

    def _attempt[T](
        self,
        room: str,
        ip: str | None,
        read: Callable[..., T],
        *args: object,
        unreadable: T | None = None,
    ) -> T | None:
        """`read(SoCo(ip), *args)`; None if the IP is empty, or its speaker is down or does not
        answer. A reply that can't be read gives `unreadable`, and a (rate-limited) warning."""
        if not ip or self._down.skips(ip, self._probe_down):
            return None
        try:
            result = read(SoCo(ip), *args)
        except _NETWORK_ERRORS as e:
            _LOG.info("speaker at %s did not answer: %s", ip, e)
            self._down.failed(ip)
            return None
        # Broad: SoCo parses as it reads, and its parsers raise ParseError, KeyError, ValueError
        # or SoCoException. One such reply must not stop the reading of the whole house.
        except Exception as e:  # noqa: BLE001
            self._warnings.warning(
                room, "unreadable", "%s sent a reply the hub couldn't read: %r", room, e, error=e
            )
            result = unreadable
        self._down.answered(ip)
        return result


@contextmanager
def _speaker_errors(room_name: str, warnings: LimitedWarnings) -> Iterator[None]:
    """A refused action raises NotSupported, a network failure SpeakerUnreachable, and a reply
    that can't be read SpeakerError (with a rate-limited warning). A queue change the speaker
    took but hasn't answered yet (soco_library's long adds and removals) raises StillAdding: it
    is no network failure, as the speaker took the connection."""
    try:
        yield
    except soco_library.QueueStillChanging as e:
        _LOG.info("%s took a queue change and hasn't answered yet", room_name)
        raise StillAdding(room_name) from e
    except _REFUSALS as e:
        raise NotSupported(str(e)) from e
    except _NETWORK_ERRORS as e:
        _LOG.info("%s did not answer: %s", room_name, e)
        raise SpeakerUnreachable(room_name) from e
    except _UNREADABLE as e:
        warnings.warning(
            room_name,
            "unreadable",
            "%s sent a reply the hub couldn't read: %r",
            room_name,
            e,
            error=e,
        )
        raise SpeakerError(room_name) from e


def _offline(
    uuid: str,
    ip: str,
    name: str,
    model: str,
    is_visible: bool,
    pair_uuids: tuple[str, ...] = (),
    stereo_pair: bool = False,
) -> RawSpeaker:
    return RawSpeaker(uuid, ip, name, model, 0, False, is_visible, False, pair_uuids, stereo_pair)


def _idle() -> tuple[str, dict, dict, int]:
    """Transport, track_info, media_info and group volume for a group nobody could read."""
    return "STOPPED", {}, {}, 0


def _read_topology(zone: SoCo) -> list[TopologyGroup]:
    # Explicit [] args: else SoCo first fetches the service description with a fixed 10 s timeout.
    response = zone.zoneGroupTopology.GetZoneGroupState([])
    try:
        return parse_zone_group_state(response["ZoneGroupState"])
    except (ET.ParseError, KeyError) as e:  # a malformed reply: the next speaker is asked
        raise SoCoException(f"malformed zone group state: {e!r}") from e


def _read_group(zone: SoCo, coordinator_uuid: str) -> tuple[str, dict, dict, int, float]:
    """Transport state, track, media and group volume, read from a group coordinator, and when
    the track (with its position) was read, by the hub's wall clock."""
    transport = zone.get_current_transport_info()["current_transport_state"]
    track_info = zone.get_current_track_info()
    read_at = time.time()
    return (
        transport,
        track_info,
        zone.get_current_media_info(),
        # ZoneGroup.volume asks only the coordinator, so SoCo doesn't poll its own topology.
        ZoneGroup(coordinator_uuid, zone).volume,
        read_at,
    )


def _read_play_mode(zone: SoCo) -> tuple[bool, Repeat]:
    """The group's shuffle and repeat, read from its coordinator."""
    mode = _field(zone.avTransport.GetTransportSettings([_INSTANCE]), "PlayMode")
    if mode not in _PLAY_MODES:
        raise SoCoException(f"unknown play mode: {mode!r}")
    return _PLAY_MODES[mode]


def _read_crossfade(zone: SoCo) -> bool:
    return _flag(zone.avTransport.GetCrossfadeMode([_INSTANCE]), "CrossfadeMode")


def _read_sleep_timer(zone: SoCo) -> int | None:
    """The seconds left on the group's sleep timer; None if there is none."""
    reply = zone.avTransport.GetRemainingSleepTimerDuration([_INSTANCE])
    left = _field(reply, "RemainingSleepTimerDuration")  # "H:MM:SS", or "" for none
    if not left:
        return None
    seconds = soco_library.parse_hms(left)
    if seconds is None:
        raise SoCoException(f"sleep timer is not H:MM:SS: {left!r}")
    return seconds


def _zone_attributes(zone: SoCo) -> ZoneAttributes:
    reply = zone.deviceProperties.GetZoneAttributes([])
    try:
        return ZoneAttributes(
            reply["CurrentZoneName"], reply["CurrentIcon"], reply["CurrentConfiguration"]
        )
    except (KeyError, TypeError) as e:  # SoCo gives True for a reply without values
        raise SoCoException(f"malformed zone attributes: {e!r}") from e


def _set_zone_attributes(attributes: ZoneAttributes, zone: SoCo) -> None:
    # Every argument given: SoCo's player_name setter sends an empty icon and configuration.
    zone.deviceProperties.SetZoneAttributes(
        [
            ("DesiredZoneName", attributes.name),
            ("DesiredIcon", attributes.icon),
            ("DesiredConfiguration", attributes.configuration),
        ]
    )


def _read_speaker(zone: SoCo) -> tuple[int, bool, str]:
    """Volume, mute and model name. SoCo caches the model after the first fetch."""
    # get_speaker_info ignores config.REQUEST_TIMEOUT, so it gets its own bound.
    info = zone.get_speaker_info(timeout=REQUEST_TIMEOUT)
    return zone.volume, zone.mute, info["model_name"]


# -- room settings: SoCo's properties' actions, with explicit arguments ---------------------------
# SoCo's status_light and buttons_enabled send none (a fixed 10 s first), and it has no line-in
# settings; its bass and treble add a Channel the speakers' descriptions don't list.


def lists_line_in(description: bytes) -> bool:
    """Whether a speaker's device description lists the AudioIn service: a line-in socket.

    VirtualLineIn, which every speaker lists, is not one. ET.ParseError if it is not XML, and
    ValueError if it is no device description.
    """
    device = ET.fromstring(description).find(f"{_DEVICE}device")
    if device is None:
        raise ValueError("not a device description")
    services = device.iter(f"{_DEVICE}serviceType")
    return any(":service:AudioIn:" in (service.text or "") for service in services)


def _lists_line_in(zone: SoCo) -> bool:
    url = f"http://{zone.ip_address}:1400/xml/device_description.xml"
    reply = requests.get(url, timeout=REQUEST_TIMEOUT)
    try:
        reply.raise_for_status()
        return lists_line_in(reply.content)
    except (requests.HTTPError, ValueError) as e:  # it answered, but not with its description
        raise SoCoException(f"unreadable device description: {e!r}") from e


def _read_settings(line_in: bool, autoplay: bool, zone: SoCo) -> RoomSettings:
    rendering, device = zone.renderingControl, zone.deviceProperties
    bass = _number(rendering.GetBass([_INSTANCE]), "CurrentBass")
    treble = _number(rendering.GetTreble([_INSTANCE]), "CurrentTreble")
    loudness = _flag(rendering.GetLoudness([_INSTANCE, _MASTER]), "CurrentLoudness")
    left = _number(rendering.GetVolume([_INSTANCE, ("Channel", "LF")]), "CurrentVolume")
    right = _number(rendering.GetVolume([_INSTANCE, ("Channel", "RF")]), "CurrentVolume")
    light = _on(device.GetLEDState([]), "CurrentLEDState")
    locked = _on(device.GetButtonLockState([]), "CurrentButtonLockState")
    return RoomSettings(
        bass=bass,
        treble=treble,
        loudness=loudness,
        balance=right - left,  # SoCo's balance, (left, right) volumes, as one number
        status_light=light,
        buttons_locked=locked,
        line_in=_read_line_in(zone, autoplay) if line_in else None,
    )


def _read_line_in(zone: SoCo, autoplay: bool) -> LineIn:
    audio_in, device = zone.audioIn, zone.deviceProperties
    name = _field(audio_in.GetAudioInputAttributes([]), "CurrentName")
    # The Sonos app sets both channels' levels to one source level: the left one is it.
    level = _number(audio_in.GetLineInLevel([]), "CurrentLeftLineInLevel")
    if not autoplay:
        return LineIn(name, level, None, None, None, None)
    room = _field(device.GetAutoplayRoomUUID([_AUTOPLAY_SOURCE]), "RoomUUID")
    # Kept whether autoplay sets it or not, so setting it again can start from it.
    stored = _number(device.GetAutoplayVolume([_AUTOPLAY_SOURCE]), "CurrentVolume")
    used = _flag(device.GetUseAutoplayVolume([_AUTOPLAY_SOURCE]), "UseVolume")
    linked = _flag(device.GetAutoplayLinkedZones([_AUTOPLAY_SOURCE]), "IncludeLinkedZones")
    return LineIn(name, level, room or None, stored if used else None, linked, stored)


def _write_settings(changes: dict[str, Any], zone: SoCo) -> None:
    """Send `changes` (checked by check_room_settings) to one speaker, one action each."""
    rendering, device = zone.renderingControl, zone.deviceProperties
    if "bass" in changes:
        rendering.SetBass([_INSTANCE, ("DesiredBass", changes["bass"])])
    if "treble" in changes:
        rendering.SetTreble([_INSTANCE, ("DesiredTreble", changes["treble"])])
    if "loudness" in changes:
        rendering.SetLoudness([_INSTANCE, _MASTER, ("DesiredLoudness", _bit(changes["loudness"]))])
    if "balance" in changes:
        # As SoCo's balance: the side it leans to at full volume, the other turned down.
        balance = changes["balance"]
        rendering.SetVolume(
            [_INSTANCE, ("Channel", "LF"), ("DesiredVolume", 100 - max(balance, 0))]
        )
        rendering.SetVolume(
            [_INSTANCE, ("Channel", "RF"), ("DesiredVolume", 100 + min(balance, 0))]
        )
    if "status_light" in changes:
        device.SetLEDState([("DesiredLEDState", "On" if changes["status_light"] else "Off")])
    if "buttons_locked" in changes:
        locked = "On" if changes["buttons_locked"] else "Off"
        device.SetButtonLockState([("DesiredButtonLockState", locked)])
    if "line_in" in changes:
        _write_line_in(changes["line_in"], zone)


def _write_line_in(changes: dict[str, Any], zone: SoCo) -> None:
    audio_in, device = zone.audioIn, zone.deviceProperties
    if "name" in changes:
        icon = _field(audio_in.GetAudioInputAttributes([]), "CurrentIcon")  # kept as it is
        audio_in.SetAudioInputAttributes([("DesiredName", changes["name"]), ("DesiredIcon", icon)])
    if "level" in changes:
        level = changes["level"]
        audio_in.SetLineInLevel(
            [("DesiredLeftLineInLevel", level), ("DesiredRightLineInLevel", level)]
        )
    if "autoplay_room_uuid" in changes:
        room = changes["autoplay_room_uuid"] or ""  # "": no autoplay
        device.SetAutoplayRoomUUID([("RoomUUID", room), _AUTOPLAY_SOURCE])
    if "autoplay_volume" in changes:
        volume = changes["autoplay_volume"]
        if volume is not None:  # the volume first, so autoplay never uses an old one
            device.SetAutoplayVolume([("Volume", volume), _AUTOPLAY_SOURCE])
        device.SetUseAutoplayVolume([("UseVolume", _bit(volume is not None)), _AUTOPLAY_SOURCE])
    if "autoplay_include_linked" in changes:
        linked = _bit(changes["autoplay_include_linked"])
        device.SetAutoplayLinkedZones([("IncludeLinkedZones", linked), _AUTOPLAY_SOURCE])


def _field(reply: object, key: str) -> str:
    """`reply[key]`; SoCoException for a reply without it (SoCo gives True for one without
    values)."""
    value = reply.get(key) if isinstance(reply, dict) else None
    if not isinstance(value, str):
        raise SoCoException(f"reply without {key}")
    return value


def _number(reply: object, key: str) -> int:
    try:
        return int(_field(reply, key))
    except ValueError as e:
        raise SoCoException(f"{key} is not a whole number") from e


def _flag(reply: object, key: str) -> bool:
    """A UPnP boolean."""
    value = _field(reply, key).lower()
    if value not in ("0", "1", "false", "true", "no", "yes"):
        raise SoCoException(f"{key} is not a boolean")
    return value in ("1", "true", "yes")


def _on(reply: object, key: str) -> bool:
    """An "On"/"Off" state."""
    value = _field(reply, key)
    if value not in ("On", "Off"):
        raise SoCoException(f"{key} is neither On nor Off")
    return value == "On"


def _bit(value: bool) -> str:
    return "1" if value else "0"
