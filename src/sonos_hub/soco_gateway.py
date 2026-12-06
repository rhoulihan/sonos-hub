"""SocoGateway: the real speakers over SoCo, and the pure build_state() that folds raw reads."""

import logging
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import NamedTuple, cast
from urllib.parse import urlparse

from soco import SoCo, config
from soco import events as soco_events
from soco.exceptions import NotSupportedException, SoCoException, SoCoUPnPException
from soco.groups import ZoneGroup

from sonos_hub.gateway import NotSupported, SpeakerUnreachable, UnknownRoom
from sonos_hub.model import Favorite, Group, QueueItem, Room, SystemState, Track, Transport

_LOG = logging.getLogger(__name__)

REQUEST_TIMEOUT = 3  # seconds per speaker request, so an unplugged speaker fails fast
# requests' RequestException (timeouts, refused connections, HTTP errors) is an OSError.
_SPEAKER_ERRORS = (OSError, SoCoException)
# A speaker that answers but refuses the action: a UPnP fault, or HTTP 405.
_REFUSALS = (SoCoUPnPException, NotSupportedException)
# A failed event subscription: the speaker's failures, or ValueError when SoCo's listener could
# not start (it found no local address to listen on).
_SUBSCRIBE_ERRORS = (*_SPEAKER_ERRORS, ValueError)
# The arguments SoCo's play(), pause(), next() and previous() send.
_TRANSPORT_ARGS = [("InstanceID", 0), ("Speed", 1)]
# The UPnP services whose events change a room: playback, volume and mute, grouping.
_EVENT_SERVICES = ("avTransport", "renderingControl", "zoneGroupTopology")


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


@dataclass(frozen=True)
class RawGroup:
    """One zone group, with SoCo's transport/track/media dicts read from its coordinator."""

    coordinator_uuid: str
    member_uuids: list[str]
    transport: str
    track_info: dict
    media_info: dict
    group_volume: int


def build_state(speakers: list[RawSpeaker], groups: list[RawGroup]) -> SystemState:
    """Fold raw reads into rooms and groups.

    One Room per visible speaker. An invisible group member (stereo-pair partner, satellite)
    joins the member_uuids of the visible speaker in its group that has the same name; an
    invisible speaker that no group lists (a stereo half missing from the topology) joins the
    visible room with its name. A group lists only visible rooms, and a group with none (e.g. a
    BRIDGE) is dropped.
    """
    visible = {s.uuid: s for s in speakers if s.is_visible}
    invisible = {s.uuid: s for s in speakers if not s.is_visible}
    members = {uuid: [uuid] for uuid in visible}
    state_groups = []
    for g in groups:
        room_uuids = tuple(u for u in g.member_uuids if u in visible)
        room_by_name = {visible[u].name: u for u in room_uuids}
        for uuid in g.member_uuids:
            partner = invisible.get(uuid)
            if partner is not None and partner.name in room_by_name:
                members[room_by_name[partner.name]].append(uuid)
        if room_uuids:
            transport = cast(Transport, g.transport)  # SoCo reports one of the four states
            track = _track(g.track_info, g.media_info)
            state_groups.append(
                Group(g.coordinator_uuid, room_uuids, transport, track, g.group_volume)
            )
    grouped = {u for g in groups for u in g.member_uuids}
    room_named: dict[str, str] = {}
    for u, s in visible.items():
        room_named.setdefault(s.name, u)
    for uuid, s in invisible.items():
        if uuid not in grouped and s.name in room_named:
            members[room_named[s.name]].append(uuid)
    rooms = {
        u: Room(u, s.name, s.model, s.ip, s.volume, s.muted, s.online, tuple(members[u]))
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
    uri = media_info.get("uri") or ""
    if not uri or uri.startswith("x-rincon-queue:"):
        return None
    return media_info.get("channel") or None


# -- topology ----------------------------------------------------------------


@dataclass(frozen=True)
class TopologyMember:
    uuid: str
    ip: str
    name: str
    is_visible: bool


@dataclass(frozen=True)
class TopologyGroup:
    coordinator_uuid: str
    members: tuple[TopologyMember, ...]


def parse_zone_group_state(xml: str) -> list[TopologyGroup]:
    """Every zone group in a ZoneGroupState payload, sorted by UUID so equal topologies match.

    Satellites (home-theatre surrounds) count as invisible members of their group.
    """
    groups = []
    for group in ET.fromstring(xml).iter("ZoneGroup"):
        members = [
            TopologyMember(
                m.attrib["UUID"],
                urlparse(m.attrib["Location"]).hostname or "",
                m.get("ZoneName", ""),
                m.tag == "ZoneGroupMember" and m.get("Invisible") != "1",
            )
            for m in group.iter()
            if m.tag in ("ZoneGroupMember", "Satellite")
        ]
        members.sort(key=lambda m: m.uuid)
        groups.append(TopologyGroup(group.attrib["Coordinator"], tuple(members)))
    return sorted(groups, key=lambda g: g.coordinator_uuid)


# -- gateway -----------------------------------------------------------------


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

    Once subscribed, every visible speaker in the topology reports UPnP events through SoCo's
    threaded listener on `event_port`; load() moves the subscriptions to the new addresses.
    """

    def __init__(
        self, event_port: int, known_speakers: Callable[[], list[tuple[str, str, str, str]]]
    ) -> None:
        config.REQUEST_TIMEOUT = REQUEST_TIMEOUT
        self._event_port = event_port
        self._known_speakers = known_speakers
        self._lock = threading.Lock()
        self._loaded: dict[str, str] = {}  # uuid -> ip
        self._generation = 0  # counts load()s, so a snapshot begun before one is not kept
        self._latest: SystemState | None = None
        # Event subscriptions change under their own lock: they wait on the network.
        self._events_lock = threading.Lock()
        self._on_change: Callable[[], None] | None = None
        self._subscriptions: list[soco_events.Subscription] = []

    def load(self, speakers: list[tuple[str, str]]) -> None:
        with self._lock:
            self._loaded = dict(speakers)
            self._generation += 1
            self._latest = None  # a Discover's addresses are newer than the last snapshot's
        with self._events_lock:
            if self._on_change is not None:
                self._resubscribe(self._on_change)

    def snapshot(self) -> SystemState:
        with self._lock:
            ips = list(self._loaded.values())
            generation = self._generation
        speakers, groups = _Reading(self._known_speakers()).read(ips)
        state = build_state(speakers, groups)
        with self._lock:
            if generation == self._generation:  # else a load() came in while this one read
                self._latest = state
        return state

    # -- events ------------------------------------------------------------

    def subscribe(self, on_change: Callable[[], None]) -> None:
        """Call `on_change()` on SoCo's listener thread for every event from a visible speaker.

        Subscriptions renew themselves. A speaker that can't be subscribed, or a renewal that
        fails, is logged and left to the hub's reconcile.
        """
        config.EVENT_LISTENER_PORT = self._event_port
        # SoCo's listener read the port when soco.events was imported; set it there too.
        soco_events.event_listener.requested_port_number = self._event_port
        with self._events_lock:
            self._on_change = on_change
            self._resubscribe(on_change)

    def close(self) -> None:
        """Unsubscribe every event subscription and stop SoCo's event listener."""
        with self._events_lock:
            self._on_change = None
            self._unsubscribe_all()
        soco_events.event_listener.stop()

    def _resubscribe(self, on_change: Callable[[], None]) -> None:
        """Replace every subscription with ones for the visible speakers in the topology now."""
        self._unsubscribe_all()
        with self._lock:
            ips = list(self._loaded.values())
        topology = _Reading(self._known_speakers()).topology(ips)
        sink = _ChangeSink(on_change)
        for member in (m for group in topology for m in group.members):
            if member.is_visible and member.ip:
                self._subscribe_speaker(member, sink)

    def _subscribe_speaker(self, member: TopologyMember, sink: "_ChangeSink") -> None:
        zone = SoCo(member.ip)
        for service in _EVENT_SERVICES:
            try:
                subscription = getattr(zone, service).subscribe(auto_renew=True, event_queue=sink)
            except _SUBSCRIBE_ERRORS as e:
                _LOG.warning("no events from %s: %s", member.name, e)
                return  # its other services would fail the same way
            subscription.auto_renew_fail = partial(_renewal_failed, member.name)
            self._subscriptions.append(subscription)

    def _unsubscribe_all(self) -> None:
        subscriptions, self._subscriptions = self._subscriptions, []
        # At once: each one to a speaker that is gone waits out its own timeout.
        with ThreadPoolExecutor(max_workers=8) as pool:
            for subscription in subscriptions:
                pool.submit(subscription.unsubscribe, strict=False)  # failures are logged by SoCo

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
                except (SpeakerUnreachable, NotSupported) as e:  # skip it, as if offline
                    _LOG.warning("party: skipped %s", room.name, exc_info=e)

    def _send[T](self, uuid: str, command: Callable[[SoCo], T]) -> T:
        """`command(SoCo(ip))` for room `uuid`, with the speaker's failures as gateway errors."""
        target = self._target(uuid)
        if not target.ip:
            raise SpeakerUnreachable(target.name)
        with _speaker_errors(target.name):
            return command(SoCo(target.ip))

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

    # -- later tasks -------------------------------------------------------

    def favorites(self) -> list[Favorite]:
        raise NotImplementedError("Task 8")

    def play_favorite(self, coord: str, favorite_id: str) -> None:
        raise NotImplementedError("Task 8")

    def play_uri(self, coord: str, uri: str, title: str, radio: bool) -> None:
        raise NotImplementedError("Task 8")

    def queue(self, coord: str) -> list[QueueItem]:
        raise NotImplementedError("Task 8")

    def play_from_queue(self, coord: str, index: int) -> None:
        raise NotImplementedError("Task 8")

    def remove_from_queue(self, coord: str, index: int) -> None:
        raise NotImplementedError("Task 8")

    def move_in_queue(self, coord: str, index: int, new_index: int) -> None:
        raise NotImplementedError("Task 8")

    def clear_queue(self, coord: str) -> None:
        raise NotImplementedError("Task 8")


class _Reading:
    """The network reads behind one snapshot.

    A speaker that fails once is offline for the rest of the reading and is not asked again, so
    each unreachable speaker costs one REQUEST_TIMEOUT.
    """

    def __init__(self, known_rows: list[tuple[str, str, str, str]]) -> None:
        self._known = {uuid: (ip, name, model) for uuid, ip, name, model in known_rows}
        self._down: set[str] = set()  # IPs that failed

    def read(self, loaded_ips: list[str]) -> tuple[list[RawSpeaker], list[RawGroup]]:
        topology = self.topology(loaded_ips)
        speakers: list[RawSpeaker] = []
        groups: list[RawGroup] = []
        for group in topology:
            if any(m.is_visible for m in group.members):  # a BRIDGE's group holds no room
                groups.append(self._group(group))
                speakers += [self._speaker(m) for m in group.members]
        unseen_speakers, unseen_groups = self._unseen(topology)
        return speakers + unseen_speakers, groups + unseen_groups

    def topology(self, ips: list[str]) -> list[TopologyGroup]:
        """The zone groups, from the first loaded speaker that answers; [] if none does."""
        for ip in ips:
            groups = self._attempt(ip, _read_topology)
            if groups is not None:
                return groups
        return []

    def _group(self, group: TopologyGroup) -> RawGroup:
        ip = next((m.ip for m in group.members if m.uuid == group.coordinator_uuid), None)
        reading = self._attempt(ip, _read_group, group.coordinator_uuid)
        transport, track_info, media_info, volume = reading or _idle()
        member_uuids = [m.uuid for m in group.members]
        return RawGroup(
            group.coordinator_uuid, member_uuids, transport, track_info, media_info, volume
        )

    def _speaker(self, m: TopologyMember) -> RawSpeaker:
        cached_model = self._known.get(m.uuid, ("", "", ""))[2]
        if not m.is_visible:  # only folded into its partner's room, so never read
            return RawSpeaker(m.uuid, m.ip, m.name, cached_model, 0, False, False, True)
        reading = self._attempt(m.ip, _read_speaker)
        if reading is None:
            return _offline(m.uuid, m.ip, m.name, cached_model, is_visible=True)
        volume, muted, model = reading
        return RawSpeaker(m.uuid, m.ip, m.name, model, volume, muted, True, True)

    def _unseen(self, topology: list[TopologyGroup]) -> tuple[list[RawSpeaker], list[RawGroup]]:
        """Known speakers missing from the topology, all offline.

        One named like a visible topology member (an unplugged stereo half) is passed on as
        invisible, so build_state folds it into that room. The rest become rooms, each in a group
        of its own; their visibility is unknown, so same-named ones (a stereo pair) fold into one
        room under the lowest UUID.
        """
        seen = {m.uuid for group in topology for m in group.members}
        shown = {m.name for group in topology for m in group.members if m.is_visible}
        speakers: list[RawSpeaker] = []
        rooms: dict[str, list[str]] = {}
        for uuid, (ip, name, model) in self._known.items():
            if uuid in seen:
                continue
            if name in shown:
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

    def _attempt[T](self, ip: str | None, read: Callable[..., T], *args: object) -> T | None:
        """`read(SoCo(ip), *args)`, or None if the IP is empty or its speaker has failed."""
        if not ip or ip in self._down:
            return None
        try:
            return read(SoCo(ip), *args)
        except _SPEAKER_ERRORS as e:
            _LOG.info("speaker at %s did not answer: %s", ip, e)
            self._down.add(ip)
            return None


class _ChangeSink:
    """A subscription's event queue that reports each event instead of keeping it.

    SoCo's listener thread puts every event for the subscription here.
    """

    def __init__(self, on_change: Callable[[], None]) -> None:
        self._on_change = on_change

    def put(self, event: object) -> None:
        self._on_change()


def _renewal_failed(room_name: str, error: Exception) -> None:
    """SoCo cancels a subscription whose renewal fails; the hub's reconcile carries on without."""
    _LOG.warning("events from %s stopped: renewal failed: %s", room_name, error)


@contextmanager
def _speaker_errors(room_name: str) -> Iterator[None]:
    """A refused action raises NotSupported; any other speaker failure SpeakerUnreachable."""
    try:
        yield
    except _REFUSALS as e:
        raise NotSupported(str(e)) from e
    except _SPEAKER_ERRORS as e:
        _LOG.info("%s did not answer: %s", room_name, e)
        raise SpeakerUnreachable(room_name) from e


def _offline(uuid: str, ip: str, name: str, model: str, is_visible: bool) -> RawSpeaker:
    return RawSpeaker(uuid, ip, name, model, 0, False, is_visible, False)


def _idle() -> tuple[str, dict, dict, int]:
    """Transport, track_info, media_info and group volume for a group nobody could read."""
    return "STOPPED", {}, {}, 0


def _read_topology(zone: SoCo) -> list[TopologyGroup]:
    # Explicit [] args: else SoCo first fetches the service description with a fixed 10 s timeout.
    response = zone.zoneGroupTopology.GetZoneGroupState([])
    try:
        return parse_zone_group_state(response["ZoneGroupState"])
    except (ET.ParseError, KeyError) as e:  # a malformed reply counts as no answer
        raise SoCoException(f"malformed zone group state: {e!r}") from e


def _read_group(zone: SoCo, coordinator_uuid: str) -> tuple[str, dict, dict, int]:
    """Transport state, track, media and group volume, read from a group coordinator."""
    return (
        zone.get_current_transport_info()["current_transport_state"],
        zone.get_current_track_info(),
        zone.get_current_media_info(),
        # ZoneGroup.volume asks only the coordinator, so SoCo doesn't poll its own topology.
        ZoneGroup(coordinator_uuid, zone).volume,
    )


def _read_speaker(zone: SoCo) -> tuple[int, bool, str]:
    """Volume, mute and model name. SoCo caches the model after the first fetch."""
    # get_speaker_info ignores config.REQUEST_TIMEOUT, so it gets its own bound.
    info = zone.get_speaker_info(timeout=REQUEST_TIMEOUT)
    return zone.volume, zone.mute, info["model_name"]
