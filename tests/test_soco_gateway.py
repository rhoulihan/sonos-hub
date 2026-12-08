"""SocoGateway against stand-in speakers: topology, offline rooms, fail-fast reads, commands,
the down-speaker back-off and event subscriptions."""

import asyncio
import logging
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest
import soco
import soco.events
from requests.exceptions import ConnectTimeout, HTTPError, ReadTimeout
from soco.exceptions import NotSupportedException, SoCoException, SoCoUPnPException

from sonos_hub import gateway as gateway_module
from sonos_hub import soco_alarms, soco_events, soco_gateway, soco_library
from sonos_hub.config import Settings
from sonos_hub.gateway import (
    CannotPair,
    InvalidAlarm,
    NotSupported,
    PartlyRenamed,
    SonosGateway,
    SpeakerError,
    SpeakerUnreachable,
    StillAdding,
    UnknownItem,
    UnknownRoom,
)
from sonos_hub.main import build_gateway
from sonos_hub.model import (
    WEEK,
    Alarm,
    AlarmList,
    AlarmSource,
    Group,
    LineIn,
    Room,
    RoomSettings,
    Separated,
    Track,
)
from sonos_hub.soco_events import SERVICES
from sonos_hub.soco_gateway import (
    DOWN_S,
    SocoGateway,
    TopologyGroup,
    TopologyMember,
    lists_line_in,
    parse_zone_group_state,
)
from sonos_hub.state_hub import StateHub

LIVING, DEN, KITCHEN, PATIO, KITCHEN_R, BRIDGE = (
    f"RINCON_000E58A1B2C{n}01400" for n in range(3, 9)
)
# Store rows (uuid, ip, name, model), ordered by uuid like Store.speaker_rows().
# KITCHEN_R is the Kitchen stereo pair's right channel.
HOME = [
    (LIVING, "192.168.1.21", "Living Room", "Sonos Play:3"),
    (DEN, "192.168.1.22", "Den", "Sonos Play:3"),
    (KITCHEN, "192.168.1.23", "Kitchen", "Sonos Play:5"),
    (PATIO, "192.168.1.24", "Patio", "Sonos Connect:Amp"),
    (KITCHEN_R, "192.168.1.25", "Kitchen", "Sonos Play:5"),
]
BRIDGE_ROW = (BRIDGE, "192.168.1.26", "BRIDGE", "Sonos Bridge")
ROWS = {row[0]: row for row in [*HOME, BRIDGE_ROW]}
IP = {uuid: row[1] for uuid, row in ROWS.items()}
INVISIBLE = ' Invisible="1"'
PAIR = f' ChannelMapSet="{KITCHEN}:LF,LF;{KITCHEN_R}:RF,RF"'  # on both speakers of a stereo pair
ICON = "x-rincon-roomicon:living"  # a speaker's room icon, as GetZoneAttributes reports it


def _member(
    uuid: str, attrs: str = "", inner: str = "", tag: str = "ZoneGroupMember", name: str = ""
) -> str:
    _, ip, row_name, _ = ROWS[uuid]
    name = name or row_name
    location = f"http://{ip}:1400/xml/device_description.xml"
    return f'<{tag} UUID="{uuid}" Location="{location}" ZoneName="{name}"{attrs}>{inner}</{tag}>'


def _zgs(*groups: tuple[str, str]) -> str:
    """A ZoneGroupState payload from (coordinator uuid, member elements) pairs."""
    body = "".join(f'<ZoneGroup Coordinator="{c}" ID="{c}:7">{m}</ZoneGroup>' for c, m in groups)
    return f"<ZoneGroupState><ZoneGroups>{body}</ZoneGroups><VanishedDevices/></ZoneGroupState>"


# Living Room + Den + Kitchen (the pair) grouped under Living Room; Patio alone.
TOPOLOGY = _zgs(
    (LIVING, _member(LIVING) + _member(DEN) + _member(KITCHEN) + _member(KITCHEN_R, INVISIBLE)),
    (PATIO, _member(PATIO)),
)
NO_TRACK = dict.fromkeys(("title", "artist", "album", "album_art", "position", "uri"), "")
# A real Play:3's device description (no line-in), and the service a speaker with one also lists.
PLAY3_DESCRIPTION = (
    Path(__file__).parent / "fixtures" / "device_description_play3.xml"
).read_text()
AUDIO_IN_SERVICE = (
    "<service><serviceType>urn:schemas-upnp-org:service:AudioIn:1</serviceType>"
    "<serviceId>urn:upnp-org:serviceId:AudioIn</serviceId>"
    "<controlURL>/AudioIn/Control</controlURL><eventSubURL>/AudioIn/Event</eventSubURL>"
    "<SCPDURL>/xml/AudioIn1.xml</SCPDURL></service>"
)


class FakeSubscription:
    """Stands in for a soco.events.Subscription to one service of one speaker."""

    def __init__(self, service: str, requested_timeout, auto_renew: bool, event_queue) -> None:
        self.service, self.auto_renew, self.events = service, auto_renew, event_queue
        self.requested_timeout = requested_timeout
        self.auto_renew_fail = None  # SoCo calls it from its renewal thread when a renewal fails
        self.is_subscribed = True  # SoCo clears it when it cancels a subscription
        self.unsubscribed = False

    def event(self) -> None:
        """A NOTIFY arrives: SoCo's listener thread puts the event on the subscription's queue."""
        self.events.put(object())

    def unsubscribe(self, strict: bool = True) -> None:
        self.is_subscribed, self.unsubscribed = False, True


class FakeListener:
    """Stands in for SoCo's process-wide event listener, which the first subscription starts.

    Like SoCo's, it listens on the first port from the requested one that is not `taken`.
    """

    def __init__(self) -> None:
        self.requested_port_number = 1400  # what SoCo's listener reads at import
        self.taken: set[int] = set()  # ports something else on the host listens on
        self.is_running, self.address, self.stopped = False, (), False

    def start(self) -> None:
        port = self.requested_port_number
        while port in self.taken:
            port += 1
        self.is_running, self.address = True, ("192.168.1.10", port)

    def stop(self) -> None:
        self.is_running, self.stopped = False, True


class FakeZone:
    """Stands in for soco.SoCo at one IP: the reads and commands SocoGateway makes, each recorded.

    While `online` is False every call raises ConnectTimeout, as SoCo does for an unplugged speaker.
    A call named in `refuse` (a command, or a read such as "GetPositionInfo") raises that exception
    instead, as a speaker's UPnP fault or a reply SoCo can't parse does; `refuse["subscribe"]`
    fails every event subscription.
    """

    def __init__(
        self,
        online: bool = True,
        topology: str = "",
        model: str = "",
        uid: str = "",
        name: str = "",
    ) -> None:
        self.online, self.topology, self.model, self.uid_value = online, topology, model, uid
        self.zone_name, self.icon, self.configuration = name, ICON, "1"
        self.volume_value, self.muted, self.group_volume = 20, False, 20
        self.transport, self.track, self.media = "STOPPED", NO_TRACK, {"uri": "", "channel": ""}
        # Room settings as the speaker keeps them: UPnP's strings, by the name of its reply.
        self.settings = {
            "CurrentBass": "0",
            "CurrentTreble": "0",
            "CurrentLoudness": "1",
            "LF": "100",  # each channel's volume: SoCo's balance
            "RF": "100",
            "CurrentLEDState": "On",
            "CurrentButtonLockState": "Off",
            "CurrentName": "Audio Component",  # the line-in's name and icon
            "CurrentIcon": "AudioComponent",
            "CurrentLeftLineInLevel": "4",
            "CurrentRightLineInLevel": "4",
            "RoomUUID": "",  # autoplay: off
            "CurrentVolume": "50",
            "UseVolume": "0",
            "IncludeLinkedZones": "0",
        }
        self.line_in = False  # whether its device description lists AudioIn (a line-in socket)
        # Its group's play modes, kept by AVTransport while it leads one: UPnP's strings.
        self.modes = {
            "PlayMode": "NORMAL",
            "CrossfadeMode": "0",
            "RemainingSleepTimerDuration": "",  # no sleep timer
        }
        self.modes_asked: list[tuple[str, object]] = []  # play modes read, with their args
        self.calls: list[str] = []
        self.sent: list[tuple[str, object]] = []  # commands that went through, with their args
        self.asked: list[tuple[str, object]] = []  # settings read, with their args
        self.refuse: dict[str, Exception] = {}
        self.info_timeouts: list[object] = []
        self.description_timeouts: list[object] = []
        self.subscriptions: list[FakeSubscription] = []
        # Actions take SoCo's explicit argument list; a call without one would make real SoCo
        # fetch the service description first, outside REQUEST_TIMEOUT.
        self.zoneGroupTopology = SimpleNamespace(
            GetZoneGroupState=lambda args: self._call(
                "GetZoneGroupState", {"ZoneGroupState": self.topology}
            ),
            subscribe=partial(self._subscribe, "zoneGroupTopology"),
        )
        self.renderingControl = SimpleNamespace(
            subscribe=partial(self._subscribe, "renderingControl"),
            GetBass=partial(self._ask, "GetBass", ["CurrentBass"]),
            GetTreble=partial(self._ask, "GetTreble", ["CurrentTreble"]),
            GetLoudness=partial(self._ask, "GetLoudness", ["CurrentLoudness"]),
            GetVolume=self._channel_volume,
            SetBass=partial(self._keep, "SetBass", {"DesiredBass": "CurrentBass"}),
            SetTreble=partial(self._keep, "SetTreble", {"DesiredTreble": "CurrentTreble"}),
            SetLoudness=partial(self._keep, "SetLoudness", {"DesiredLoudness": "CurrentLoudness"}),
            SetVolume=self._set_channel_volume,
        )
        self.audioIn = SimpleNamespace(
            GetAudioInputAttributes=partial(
                self._ask_line_in, "GetAudioInputAttributes", ["CurrentName", "CurrentIcon"]
            ),
            SetAudioInputAttributes=partial(
                self._keep_line_in,
                "SetAudioInputAttributes",
                {"DesiredName": "CurrentName", "DesiredIcon": "CurrentIcon"},
            ),
            GetLineInLevel=partial(
                self._ask_line_in,
                "GetLineInLevel",
                ["CurrentLeftLineInLevel", "CurrentRightLineInLevel"],
            ),
            SetLineInLevel=partial(
                self._keep_line_in,
                "SetLineInLevel",
                {
                    "DesiredLeftLineInLevel": "CurrentLeftLineInLevel",
                    "DesiredRightLineInLevel": "CurrentRightLineInLevel",
                },
            ),
        )
        self.groupRenderingControl = SimpleNamespace(
            SnapshotGroupVolume=lambda args: self._call("SnapshotGroupVolume", True),
            GetGroupVolume=lambda args: self._call(
                "GetGroupVolume", {"CurrentVolume": str(self.group_volume)}
            ),
            SetGroupVolume=lambda args: self._send("SetGroupVolume", args),
        )
        self.avTransport = SimpleNamespace(
            **{a: partial(self._send, a) for a in ("Play", "Pause", "Next", "Previous")},
            subscribe=partial(self._subscribe, "avTransport"),
            # Each read's reply has its other values too, as a Play:3's has.
            GetTransportSettings=partial(
                self._ask_mode, "GetTransportSettings", "PlayMode", RecQualityMode="NOT_IMPLEMENTED"
            ),
            GetCrossfadeMode=partial(self._ask_mode, "GetCrossfadeMode", "CrossfadeMode"),
            GetRemainingSleepTimerDuration=partial(
                self._ask_mode,
                "GetRemainingSleepTimerDuration",
                "RemainingSleepTimerDuration",
                CurrentSleepTimerGeneration="0",
            ),
            SetPlayMode=partial(self._keep_mode, "SetPlayMode", "NewPlayMode", "PlayMode"),
            SetCrossfadeMode=partial(
                self._keep_mode, "SetCrossfadeMode", "CrossfadeMode", "CrossfadeMode"
            ),
            ConfigureSleepTimer=partial(
                self._keep_mode,
                "ConfigureSleepTimer",
                "NewSleepTimerDuration",
                "RemainingSleepTimerDuration",
            ),
        )
        self.deviceProperties = SimpleNamespace(
            GetZoneAttributes=lambda args: self._call(
                "GetZoneAttributes",
                {
                    "CurrentZoneName": self.zone_name,
                    "CurrentIcon": self.icon,
                    "CurrentConfiguration": self.configuration,
                },
            ),
            SetZoneAttributes=self._set_zone_attributes,
            # Stereo pairs: sent to the left speaker, as SoCo's create_stereo_pair and
            # separate_stereo_pair send them.
            AddBondedZones=partial(self._send, "AddBondedZones"),
            RemoveBondedZones=partial(self._send, "RemoveBondedZones"),
            GetLEDState=partial(self._ask, "GetLEDState", ["CurrentLEDState"]),
            SetLEDState=partial(self._keep, "SetLEDState", {"DesiredLEDState": "CurrentLEDState"}),
            GetButtonLockState=partial(self._ask, "GetButtonLockState", ["CurrentButtonLockState"]),
            SetButtonLockState=partial(
                self._keep,
                "SetButtonLockState",
                {"DesiredButtonLockState": "CurrentButtonLockState"},
            ),
            # The autoplay actions echo their Source argument, cut to 4 characters, as S1 does.
            GetAutoplayRoomUUID=partial(self._ask_autoplay, "GetAutoplayRoomUUID", ["RoomUUID"]),
            SetAutoplayRoomUUID=partial(
                self._keep, "SetAutoplayRoomUUID", {"RoomUUID": "RoomUUID"}
            ),
            GetAutoplayVolume=partial(self._ask_autoplay, "GetAutoplayVolume", ["CurrentVolume"]),
            SetAutoplayVolume=partial(self._keep, "SetAutoplayVolume", {"Volume": "CurrentVolume"}),
            GetUseAutoplayVolume=partial(self._ask_autoplay, "GetUseAutoplayVolume", ["UseVolume"]),
            SetUseAutoplayVolume=partial(
                self._keep, "SetUseAutoplayVolume", {"UseVolume": "UseVolume"}
            ),
            GetAutoplayLinkedZones=partial(
                self._ask_autoplay, "GetAutoplayLinkedZones", ["IncludeLinkedZones"]
            ),
            SetAutoplayLinkedZones=partial(
                self._keep, "SetAutoplayLinkedZones", {"IncludeLinkedZones": "IncludeLinkedZones"}
            ),
        )

    def _ask(self, action: str, keys: list[str], args: list[tuple[str, object]]) -> dict:
        """A settings read: `keys` of `settings`, as SoCo gives a reply (every value a string)."""
        self._call(action, None)
        self.asked.append((action, args))
        return {key: self.settings[key] for key in keys}

    def _ask_mode(
        self, action: str, key: str, args: list[tuple[str, object]], **others: str
    ) -> dict:
        """A play mode read: `key` of `modes`, with the reply's `others`."""
        self._call(action, None)
        self.modes_asked.append((action, args))
        return {key: self.modes[key], **others}

    def _keep_mode(self, action: str, arg: str, key: str, args: list[tuple[str, object]]) -> bool:
        """A play mode write: argument `arg` is kept, as a string, as `modes[key]`."""
        self._send(action, args)
        self.modes[key] = str(dict(args)[arg])
        return True

    def _ask_autoplay(self, action: str, keys: list[str], args: list[tuple[str, object]]) -> dict:
        return self._ask(action, keys, args) | {"Source": str(dict(args).get("Source", ""))[:4]}

    def _ask_line_in(self, action: str, keys: list[str], args: list[tuple[str, object]]) -> dict:
        self._no_line_in(action)
        return self._ask(action, keys, args)

    def _keep(self, action: str, kept: dict[str, str], args: list[tuple[str, object]]) -> bool:
        """A settings write: each argument named in `kept` is kept, as a string, in `settings`."""
        self._send(action, args)
        for arg, value in args:
            if arg in kept:
                self.settings[kept[arg]] = str(value)
        return True

    def _keep_line_in(self, action: str, kept: dict[str, str], args) -> bool:
        self._no_line_in(action)
        return self._keep(action, kept, args)

    def _no_line_in(self, action: str) -> None:
        """A speaker without AudioIn has no such service: the hub must never ask it."""
        if not self.line_in:
            self.calls.append(action)
            raise NotSupportedException(f"{action}: no AudioIn service")

    def _channel_volume(self, args: list[tuple[str, object]]) -> dict:
        self._call("GetVolume", None)
        self.asked.append(("GetVolume", args))
        return {"CurrentVolume": self.settings[str(dict(args)["Channel"])]}

    def _set_channel_volume(self, args: list[tuple[str, object]]) -> bool:
        self._send("SetVolume", args)
        values = dict(args)
        self.settings[str(values["Channel"])] = str(values["DesiredVolume"])
        return True

    def description(self, timeout: object) -> SimpleNamespace:
        """Its /xml/device_description.xml, as requests.get gives it: the Play:3's real one,
        with the AudioIn service a speaker with a line-in socket lists."""
        self._call("device_description.xml", None)
        self.description_timeouts.append(timeout)
        xml = PLAY3_DESCRIPTION
        if self.line_in:  # first in the top-level device's services, as a Play:5 lists it
            xml = xml.replace("<serviceList>", "<serviceList>" + AUDIO_IN_SERVICE, 1)
        return SimpleNamespace(status_code=200, content=xml.encode(), raise_for_status=lambda: None)

    def _call(self, action: str, result):
        self.calls.append(action)
        if not self.online:
            raise ConnectTimeout(f"{action}: timed out")
        if action in self.refuse:
            raise self.refuse[action]
        return result

    def _subscribe(
        self, service: str, requested_timeout=None, auto_renew=False, event_queue=None, strict=True
    ) -> FakeSubscription:
        self._call(f"subscribe {service}", None)
        if "subscribe" in self.refuse:
            raise self.refuse["subscribe"]
        if not soco.events.event_listener.is_running:
            soco.events.event_listener.start()
        subscription = FakeSubscription(service, requested_timeout, auto_renew, event_queue)
        self.subscriptions.append(subscription)
        return subscription

    def _send(self, action: str, args: object):
        self._call(action, None)
        self.sent.append((action, args))
        return True

    def _set_zone_attributes(self, args: list[tuple[str, str]]):
        self._send("SetZoneAttributes", args)
        self.zone_name = dict(args)["DesiredZoneName"]
        return True

    @property
    def uid(self) -> str:
        return self._call("uid", self.uid_value)

    @property
    def volume(self) -> int:
        return self._call("GetVolume", self.volume_value)

    @volume.setter
    def volume(self, value: int) -> None:
        self._send("volume", value)

    @property
    def mute(self) -> bool:
        return self._call("GetMute", self.muted)

    @mute.setter
    def mute(self, value: bool) -> None:
        self._send("mute", value)

    def join(self, master: "FakeZone") -> None:
        self._send("join", master)

    def unjoin(self) -> None:
        self._send("unjoin", None)

    def get_current_transport_info(self) -> dict:
        return self._call("GetTransportInfo", {"current_transport_state": self.transport})

    def get_current_track_info(self) -> dict:
        return self._call("GetPositionInfo", dict(self.track))

    def get_current_media_info(self) -> dict:
        return self._call("GetMediaInfo", dict(self.media))

    def get_speaker_info(self, refresh: bool = False, timeout: object = None) -> dict:
        self.info_timeouts.append(timeout)
        return self._call("device_description", {"model_name": self.model})


@pytest.fixture
def network(monkeypatch):
    """IP -> FakeZone. An IP without a registered zone behaves like an unplugged speaker."""
    zones: dict[str, FakeZone] = {}

    def zone_at(ip: str) -> FakeZone:
        zone = zones.setdefault(ip, FakeZone(False))
        zone.ip_address = ip  # as SoCo has it
        return zone

    for module in (soco_gateway, soco_events):
        monkeypatch.setattr(module, "SoCo", zone_at)

    def http_get(url: str, timeout: object = None) -> SimpleNamespace:
        """The one plain HTTP request the gateway makes: a speaker's device description."""
        parts = urlparse(url)
        assert (parts.port, parts.path) == (1400, "/xml/device_description.xml"), url
        return zone_at(parts.hostname or "").description(timeout)

    monkeypatch.setattr("requests.get", http_get)
    # SocoGateway sets these process-wide; restore them after the test.
    monkeypatch.setattr(soco.config, "REQUEST_TIMEOUT", soco.config.REQUEST_TIMEOUT)
    monkeypatch.setattr(soco.config, "EVENT_LISTENER_PORT", soco.config.EVENT_LISTENER_PORT)
    monkeypatch.setattr(soco.events, "event_listener", FakeListener())
    return zones


class Clock:
    """A monotonic clock for the down-speaker window that moves only when told."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _gateway(
    network, known=HOME, topology=TOPOLOGY, offline=frozenset(), clock=time.monotonic
) -> SocoGateway:
    """A gateway loaded with `known` (also its store rows); `offline` uuids don't answer."""
    for uuid, ip, name, model in known:
        network[ip] = FakeZone(uuid not in offline, topology, model, uuid, name)
    gateway = SocoGateway(1401, lambda: list(known), clock)
    gateway.load([(uuid, ip) for uuid, ip, _, _ in known])
    return gateway


def test_parse_zone_group_state():
    satellite = _member(KITCHEN_R, INVISIBLE, tag="Satellite")
    xml = _zgs(
        (PATIO, _member(PATIO)),
        (BRIDGE, _member(BRIDGE, INVISIBLE)),
        (DEN, _member(KITCHEN, PAIR) + _member(DEN, inner=satellite)),
    )
    assert parse_zone_group_state(xml) == [
        TopologyGroup(
            DEN,
            (
                TopologyMember(DEN, "192.168.1.22", "Den", True),
                TopologyMember(
                    KITCHEN, "192.168.1.23", "Kitchen", True, (KITCHEN, KITCHEN_R), True
                ),
                TopologyMember(KITCHEN_R, "192.168.1.25", "Kitchen", False),
            ),
        ),
        TopologyGroup(PATIO, (TopologyMember(PATIO, "192.168.1.24", "Patio", True),)),
        TopologyGroup(BRIDGE, (TopologyMember(BRIDGE, "192.168.1.26", "BRIDGE", False),)),
    ]


@pytest.mark.parametrize(
    ("channels", "stereo_pair"),
    [
        (f"{KITCHEN}:LF,LF;{KITCHEN_R}:RF,RF", True),  # a stereo pair
        (f"{KITCHEN}:RF,RF;{KITCHEN_R}:LF,LF", True),  # one, the other way round
        (f"{KITCHEN}:LF,LF;{KITCHEN_R}:RF,RF;{BRIDGE}:SW,SW", True),  # one with a Sub
        (f"{KITCHEN}:LF,RF;{KITCHEN_R}:SW,SW", False),  # a speaker and its Sub
        (f"{KITCHEN}:LF,LF", False),  # half a map
    ],
)
def test_a_channel_map_with_a_left_and_a_right_speaker_is_a_stereo_pair(channels, stereo_pair):
    xml = _zgs((KITCHEN, _member(KITCHEN, f' ChannelMapSet="{channels}"')))
    (member,) = parse_zone_group_state(xml)[0].members
    assert member.pair_uuids == tuple(c.split(":")[0] for c in channels.split(";"))
    assert member.stereo_pair is stereo_pair


def test_snapshot_reads_rooms_and_groups(network):
    gateway = _gateway(network)
    living, den, patio = network[IP[LIVING]], network[IP[DEN]], network[IP[PATIO]]
    living.transport, living.group_volume = "PLAYING", 31
    living.track = NO_TRACK | {
        "title": "Song",
        "artist": "Band",
        "album_art": "http://192.168.1.21:1400/getaa?u=x",
        "uri": "x-file-cifs://nas/song.mp3",
    }
    den.volume_value, den.muted = 12, True
    patio.media = {"uri": "x-rincon-mp3radio://example.com/stream", "channel": "Example FM"}

    state = gateway.snapshot()

    names = sorted(r.name for r in state.rooms.values())
    assert names == ["Den", "Kitchen", "Living Room", "Patio"]
    assert state.rooms[DEN] == Room(
        DEN, "Den", "Sonos Play:3", "192.168.1.22", 12, True, True, (DEN,)
    )
    song = Track(
        "Song", "Band", None, "http://192.168.1.21:1400/getaa?u=x", "x-file-cifs://nas/song.mp3"
    )
    assert state.groups == (
        Group(LIVING, (LIVING, DEN, KITCHEN), "PLAYING", song, 31, False, "off", False, None),
        Group(PATIO, (PATIO,), "STOPPED", Track(station="Example FM"), 20, False, "off", False),
    )
    assert den.info_timeouts == [3]  # the device-description fetch is bounded too
    assert "GetTransportInfo" not in den.calls  # only coordinators are asked about playback


def test_stereo_pair_is_one_room_and_the_partner_is_never_contacted(network):
    state = _gateway(network).snapshot()
    assert state.rooms[KITCHEN].member_uuids == (KITCHEN, KITCHEN_R)
    assert KITCHEN_R not in state.rooms
    assert network[IP[KITCHEN_R]].calls == []


def test_unreachable_member_is_an_offline_room_with_cached_values(network):
    state = _gateway(network, offline={DEN}).snapshot()
    assert state.rooms[DEN] == Room(
        DEN, "Den", "Sonos Play:3", "192.168.1.22", 0, False, False, (DEN,)
    )
    assert [u for u, r in state.rooms.items() if not r.online] == [DEN]
    assert DEN in state.groups[0].room_uuids
    assert len(network[IP[DEN]].calls) == 1  # one timeout, not one per read


def test_unreachable_coordinator_keeps_its_group(network):
    state = _gateway(network, offline={PATIO}).snapshot()
    assert state.rooms[PATIO].online is False
    assert state.groups[1] == Group(PATIO, (PATIO,), "STOPPED", Track(), 0)
    assert len(network[IP[PATIO]].calls) == 1


def test_topology_comes_from_the_next_speaker_if_the_first_is_unreachable(network):
    state = _gateway(network, offline={LIVING}).snapshot()
    assert network[IP[LIVING]].calls == ["GetZoneGroupState"]  # not retried for its own reads
    assert network[IP[DEN]].calls[0] == "GetZoneGroupState"
    assert not state.rooms[LIVING].online and state.rooms[DEN].online
    assert state.groups[0] == Group(LIVING, (LIVING, DEN, KITCHEN), "STOPPED", Track(), 0)


def test_no_reachable_speaker_shows_every_known_room_offline(network):
    state = _gateway(network, offline={uuid for uuid, *_ in HOME}).snapshot()
    assert not any(r.online for r in state.rooms.values())
    assert state.rooms[PATIO] == Room(
        PATIO, "Patio", "Sonos Connect:Amp", "192.168.1.24", 0, False, False, (PATIO,)
    )
    assert state.rooms[KITCHEN].member_uuids == (KITCHEN, KITCHEN_R)  # folded by name
    assert [g.room_uuids for g in state.groups] == [(LIVING,), (DEN,), (KITCHEN,), (PATIO,)]
    assert all(g.transport == "STOPPED" and g.track == Track() for g in state.groups)
    assert all(len(zone.calls) == 1 for zone in network.values())


def test_known_speaker_missing_from_topology_is_an_offline_room(network):
    topology = _zgs((LIVING, _member(LIVING) + _member(DEN)), (KITCHEN, _member(KITCHEN)))
    state = _gateway(network, HOME[:4], topology, offline={PATIO}).snapshot()
    assert state.rooms[PATIO].online is False
    assert state.groups[-1] == Group(PATIO, (PATIO,), "STOPPED", Track(), 0)
    assert network[IP[PATIO]].calls == []


def test_stereo_half_missing_from_topology_folds_into_its_room(network):
    # The pair's right channel is unplugged and Sonos has dropped it from the topology.
    topology = _zgs(
        (LIVING, _member(LIVING) + _member(DEN) + _member(KITCHEN)), (PATIO, _member(PATIO))
    )
    state = _gateway(network, topology=topology, offline={KITCHEN_R}).snapshot()
    assert [r.name for r in state.rooms.values()].count("Kitchen") == 1
    assert KITCHEN_R not in state.rooms
    assert state.rooms[KITCHEN].member_uuids == (KITCHEN, KITCHEN_R)
    assert state.rooms[KITCHEN].online
    assert [g.coordinator_uuid for g in state.groups] == [LIVING, PATIO]
    assert network[IP[KITCHEN_R]].calls == []


@pytest.mark.parametrize(
    "bad_topology",
    [
        "<ZoneGroupState><ZoneGroups>",  # truncated XML
        _zgs((LIVING, f'<ZoneGroupMember UUID="{LIVING}" ZoneName="Living Room"/>')),  # no Location
    ],
)
def test_malformed_topology_is_read_from_the_next_speaker(network, bad_topology):
    gateway = _gateway(network)
    network[IP[LIVING]].topology = bad_topology
    state = gateway.snapshot()
    assert network[IP[DEN]].calls[0] == "GetZoneGroupState"
    assert state.rooms[LIVING].online and state.rooms[DEN].online  # it answered: not offline
    assert len(state.groups) == 2


# -- replies the hub can't read ----------------------------------------------------------------
# SoCo parses each reply as it reads it: a malformed one raises ParseError, KeyError, ValueError
# or SoCoException. The speaker answered, so its room is not offline.

UNREADABLE = [
    ET.ParseError("not well-formed (invalid token): line 1, column 9"),
    KeyError("CurrentVolume"),
    ValueError("invalid literal for int() with base 10: ''"),
    SoCoException("unparseable reply"),
]


@pytest.mark.parametrize("error", UNREADABLE, ids=lambda e: type(e).__name__)
def test_unreadable_playback_leaves_the_room_online_and_its_group_idle(network, error):
    gateway = _gateway(network)
    network[IP[LIVING]].transport = "PLAYING"
    network[IP[LIVING]].refuse["GetPositionInfo"] = error  # SoCo's get_current_track_info
    state = gateway.snapshot()
    assert state.rooms[LIVING].online and state.rooms[LIVING].volume == 20
    # Its play modes are reads of their own, and read as usual.
    idle = Group(LIVING, (LIVING, DEN, KITCHEN), "STOPPED", Track(), 0, False, "off", False)
    assert state.groups[0] == idle
    assert state.groups[1].coordinator_uuid == PATIO  # the rest of the house is read as usual


@pytest.mark.parametrize("error", UNREADABLE, ids=lambda e: type(e).__name__)
def test_unreadable_volume_leaves_the_room_online(network, error):
    gateway = _gateway(network)
    network[IP[DEN]].refuse["GetVolume"] = error
    state = gateway.snapshot()
    assert state.rooms[DEN] == Room(
        DEN, "Den", "Sonos Play:3", "192.168.1.22", 0, False, True, (DEN,)
    )


def test_a_speaker_with_an_unreadable_reply_is_not_left_alone(network):
    clock = Clock()
    gateway = _gateway(network, clock=clock)
    living = network[IP[LIVING]]
    living.refuse["GetPositionInfo"] = ET.ParseError("no element found")
    gateway.snapshot()
    living.calls.clear()
    del living.refuse["GetPositionInfo"]
    living.transport = "PLAYING"
    state = gateway.snapshot()  # at once: no back-off
    assert "GetPositionInfo" in living.calls
    assert state.groups[0].transport == "PLAYING"


def test_an_unreadable_reply_is_logged_once_with_its_traceback_then_rarely(network, caplog):
    clock = Clock()
    gateway = _gateway(network, clock=clock)
    network[IP[LIVING]].refuse["GetPositionInfo"] = ET.ParseError("no element found")
    gateway.snapshot()
    [first] = [r for r in caplog.records if r.levelname == "WARNING"]
    assert "Living Room" in first.getMessage() and first.exc_info is not None
    caplog.clear()
    for _ in range(3):
        gateway.snapshot()
    clock.now += 599
    gateway.snapshot()
    assert _warnings(caplog) == []
    clock.now += 1
    gateway.snapshot()
    [again] = [r for r in caplog.records if r.levelname == "WARNING"]
    assert "Living Room" in again.getMessage() and again.exc_info is None


def test_member_without_an_address_is_offline_and_never_contacted(network):
    nowhere = (
        f'<ZoneGroupMember UUID="{DEN}" Location="/xml/device_description.xml" ZoneName="Den"/>'
    )
    topology = _zgs((LIVING, _member(LIVING) + nowhere))
    state = _gateway(network, HOME[:2], topology).snapshot()
    assert state.rooms[DEN].online is False and state.rooms[LIVING].online
    assert "" not in network


def test_bridge_is_neither_a_room_nor_contacted(network):
    topology = _zgs((PATIO, _member(PATIO)), (BRIDGE, _member(BRIDGE, INVISIBLE)))
    state = _gateway(network, [ROWS[PATIO], BRIDGE_ROW], topology).snapshot()
    assert list(state.rooms) == [PATIO]
    assert [g.coordinator_uuid for g in state.groups] == [PATIO]
    assert network[IP[BRIDGE]].calls == []


def test_gateway_satisfies_protocol_and_bounds_requests(network):
    gateway = SocoGateway(1401, list)
    assert isinstance(gateway, SonosGateway)
    assert soco.config.REQUEST_TIMEOUT == 3


def test_main_builds_a_soco_gateway_loaded_from_the_store(network, store, tmp_path):
    store.upsert_speaker(PATIO, "192.168.1.24", "Patio", "Sonos Connect:Amp")
    settings = Settings(_env_file=None, fake=False, db_path=str(tmp_path / "hub.db"))
    gateway = build_gateway(settings, store)
    assert isinstance(gateway, SocoGateway)
    state = gateway.snapshot()
    assert network["192.168.1.24"].calls == ["GetZoneGroupState"]  # loaded at startup
    assert state.rooms[PATIO].name == "Patio" and not state.rooms[PATIO].online


# -- commands ----------------------------------------------------------------------------------

TRANSPORT_ARGS = [("InstanceID", 0), ("Speed", 1)]  # what SoCo's play/pause/next/previous send


@pytest.mark.parametrize("action", ["Play", "Pause", "Next", "Previous"])
def test_transport_is_sent_to_the_coordinator_with_explicit_args(network, action):
    gateway = _gateway(network)
    getattr(gateway, action.lower())(LIVING)
    living = network[IP[LIVING]]
    assert living.sent == [(action, TRANSPORT_ARGS)]
    assert living.calls == [action]  # no household or topology lookup first


def test_volume_mute_and_group_volume(network):
    gateway = _gateway(network)
    gateway.set_volume(DEN, 30)
    gateway.set_mute(DEN, True)
    gateway.set_group_volume(LIVING, 40)
    assert network[IP[DEN]].sent == [("volume", 30), ("mute", True)]
    assert network[IP[LIVING]].sent == [
        ("SetGroupVolume", [("InstanceID", 0), ("DesiredVolume", 40)])
    ]


def test_commands_go_to_the_address_in_the_latest_topology(network):
    # DHCP moved Patio from its cached .24 to .99; the topology knows, the store does not yet.
    moved = (
        f'<ZoneGroupMember UUID="{PATIO}" ZoneName="Patio"'
        ' Location="http://192.168.1.99:1400/xml/device_description.xml"/>'
    )
    topology = _zgs((LIVING, _member(LIVING) + _member(DEN)), (PATIO, moved))
    gateway = _gateway(network, HOME[:2] + HOME[3:4], topology)
    network["192.168.1.99"] = FakeZone(True, topology, "Sonos Connect:Amp", PATIO)

    gateway.set_volume(PATIO, 30)  # before any snapshot: the loaded address
    gateway.snapshot()
    gateway.set_volume(PATIO, 31)
    gateway.load([(PATIO, "192.168.1.77")])  # a Discover's addresses are newer than any snapshot
    network["192.168.1.77"] = FakeZone(True, topology, "Sonos Connect:Amp", PATIO)
    gateway.set_volume(PATIO, 32)

    assert network[IP[PATIO]].sent == [("volume", 30)]
    assert network["192.168.1.99"].sent == [("volume", 31)]
    assert network["192.168.1.77"].sent == [("volume", 32)]


def test_snapshot_racing_a_load_does_not_bring_back_the_old_addresses(network):
    gateway = _gateway(network)
    gateway.subscribe(lambda: None)
    network["192.168.1.77"] = FakeZone(True, TOPOLOGY, "Sonos Connect:Amp", PATIO)
    living = network[IP[LIVING]]
    read_topology = living.zoneGroupTopology.GetZoneGroupState

    def topology_then_discover(args):
        reply = read_topology(args)
        gateway.load([(PATIO, "192.168.1.77")])  # a Discover lands while the snapshot reads on
        return reply

    living.zoneGroupTopology.GetZoneGroupState = topology_then_discover
    gateway.snapshot()  # reads Patio at its old .24
    assert _all_subscriptions(network) == []  # nor subscribed at the old addresses
    gateway.set_volume(PATIO, 32)
    assert network["192.168.1.77"].sent == [("volume", 32)]
    assert network[IP[PATIO]].sent == []


def test_unknown_room(network):
    gateway = _gateway(network)
    with pytest.raises(UnknownRoom):
        gateway.play("RINCON_NOPE")
    gateway.snapshot()
    with pytest.raises(UnknownRoom):
        gateway.set_volume(KITCHEN_R, 10)  # a stereo partner is part of a room, not a room
    assert network[IP[KITCHEN_R]].calls == []


@pytest.mark.parametrize("after_snapshot", [False, True], ids=["before-snapshot", "after-snapshot"])
def test_unreachable_speaker_names_its_room_after_one_attempt(network, after_snapshot):
    gateway = _gateway(network, offline={DEN})
    if after_snapshot:
        gateway.snapshot()
    den = network[IP[DEN]]
    den.calls.clear()
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.set_mute(DEN, True)
    assert e.value.room_name == "Den"
    assert den.calls == ["mute"]


def test_room_without_an_address_is_unreachable_without_contact(network):
    nowhere = (
        f'<ZoneGroupMember UUID="{DEN}" Location="/xml/device_description.xml" ZoneName="Den"/>'
    )
    gateway = _gateway(network, HOME[:2], _zgs((LIVING, _member(LIVING) + nowhere)))
    gateway.snapshot()
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.set_volume(DEN, 5)
    assert e.value.room_name == "Den"
    assert "" not in network


@pytest.mark.parametrize(
    "fault",
    [
        SoCoUPnPException("UPnP Error 701 received: Transition not available", "701", "<x/>"),
        NotSupportedException("Next not supported on 192.168.1.24"),  # HTTP 405
    ],
    ids=["upnp-fault", "http-405"],
)
def test_refused_action_is_not_supported(network, fault):
    gateway = _gateway(network)
    network[IP[PATIO]].refuse["Next"] = fault
    with pytest.raises(NotSupported):
        gateway.next(PATIO)


@pytest.mark.parametrize(
    "error",
    [SoCoException("unparseable reply"), ET.ParseError("no element found")],
    ids=["soco", "xml"],
)
def test_a_reply_to_a_command_that_cannot_be_read_is_a_speaker_error(network, caplog, error):
    """The speaker answered: it is not unreachable, and the next reading still asks it."""
    gateway = _gateway(network, clock=Clock())
    patio = network[IP[PATIO]]
    patio.refuse["Pause"] = error
    with pytest.raises(SpeakerError) as e:
        gateway.pause(PATIO)
    assert e.value.room_name == "Patio"
    assert "Patio" in caplog.text
    patio.calls.clear()
    assert gateway.snapshot().rooms[PATIO].online
    assert patio.calls != []


def test_join_sends_the_member_to_the_coordinator(network):
    gateway = _gateway(network)
    gateway.join(PATIO, LIVING)
    living = network[IP[LIVING]]
    assert network[IP[PATIO]].sent == [("join", living)]
    assert living.calls == ["uid"] and living.sent == []


@pytest.mark.parametrize(("down", "named"), [(LIVING, "Living Room"), (PATIO, "Patio")])
def test_join_names_the_room_that_did_not_answer(network, down, named):
    gateway = _gateway(network, offline={down})
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.join(PATIO, LIVING)
    assert e.value.room_name == named


def test_join_refuses_a_coordinator_address_now_held_by_another_speaker(network):
    gateway = _gateway(network)
    network[IP[LIVING]].uid_value = DEN
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.join(PATIO, LIVING)
    assert e.value.room_name == "Living Room"
    assert network[IP[PATIO]].sent == []


def test_join_with_an_unknown_member_contacts_nobody(network):
    gateway = _gateway(network)
    with pytest.raises(UnknownRoom):
        gateway.join("RINCON_NOPE", LIVING)
    assert network[IP[LIVING]].calls == []


def test_unjoin(network):
    gateway = _gateway(network)
    gateway.unjoin(DEN)
    assert network[IP[DEN]].sent == [("unjoin", None)]


def test_party_joins_every_reachable_room_to_the_playing_group(network):
    gateway = _gateway(network, offline={DEN})
    patio = network[IP[PATIO]]
    patio.transport = "PLAYING"
    gateway.party()
    assert network[IP[LIVING]].sent == [("join", patio)]
    assert network[IP[KITCHEN]].sent == [("join", patio)]
    assert network[IP[DEN]].sent == [] and network[IP[KITCHEN_R]].calls == []
    assert patio.sent == []


@pytest.mark.parametrize(
    "failure",
    [
        ConnectTimeout("SetAVTransportURI: timed out"),  # unplugged since the snapshot
        SoCoUPnPException("UPnP Error 800 received", "800", "<x/>"),  # refused
        SoCoException("unparseable reply"),  # answered with a reply SoCo can't read
    ],
    ids=["unreachable", "refused", "unreadable"],
)
def test_party_skips_a_room_that_fails_to_join_and_carries_on(network, caplog, failure):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.transport = "PLAYING"
    network[IP[LIVING]].refuse["join"] = failure  # the first room party tries
    gateway.party()
    assert network[IP[LIVING]].sent == []
    assert network[IP[DEN]].sent == [("join", patio)]
    assert network[IP[KITCHEN]].sent == [("join", patio)]
    assert ("WARNING", "party: skipped Living Room") in [
        (r.levelname, r.getMessage()) for r in caplog.records
    ]


def test_party_without_playback_gathers_into_the_first_group(network):
    gateway = _gateway(network)
    gateway.party()
    assert network[IP[PATIO]].sent == [("join", network[IP[LIVING]])]
    assert all(network[IP[u]].sent == [] for u in (LIVING, DEN, KITCHEN))


def test_party_with_no_reachable_coordinator_is_unreachable(network):
    gateway = _gateway(network, offline={uuid for uuid, *_ in HOME})
    with pytest.raises(SpeakerUnreachable):
        gateway.party()


# -- the down-speaker back-off ------------------------------------------------------------------


def test_a_reading_never_asks_a_down_speaker_again(network):
    """The readings after commands and events: an unplugged speaker must not slow them down."""
    clock = Clock()
    gateway = _gateway(network, offline={LIVING}, clock=clock)  # asked first for the topology
    living = network[IP[LIVING]]
    gateway.snapshot()
    assert living.calls == ["GetZoneGroupState"]

    living.calls.clear()
    for _ in range(3):
        clock.now += DOWN_S * 10
        state = gateway.snapshot()
    assert living.calls == [] and not state.rooms[LIVING].online
    assert network[IP[DEN]].calls.count("GetZoneGroupState") == 4  # the topology came from Den


def test_a_probing_reading_asks_a_down_speaker_again_once_its_window_ends(network):
    """The hub's reconcile probes: a speaker that is back comes back online."""
    clock = Clock()
    gateway = _gateway(network, offline={LIVING}, clock=clock)
    living = network[IP[LIVING]]
    gateway.snapshot()
    living.calls.clear()
    clock.now += DOWN_S - 1
    gateway.snapshot(probe_down=True)
    assert living.calls == []  # not even a probe within the window

    clock.now += 1
    gateway.snapshot(probe_down=True)
    assert living.calls == ["GetZoneGroupState"]  # tried again once, then down again
    living.calls.clear()
    gateway.snapshot()
    assert living.calls == []


def test_speaker_that_answers_a_probe_is_online_again(network):
    clock = Clock()
    gateway = _gateway(network, offline={DEN}, clock=clock)
    gateway.snapshot()
    network[IP[DEN]].online = True
    clock.now += DOWN_S
    assert not gateway.snapshot().rooms[DEN].online  # not probed
    assert gateway.snapshot(probe_down=True).rooms[DEN].online
    assert gateway.snapshot().rooms[DEN].online


def test_load_forgets_which_speakers_were_down(network):
    """A Discover has just heard from the speakers it loads."""
    gateway = _gateway(network, offline={DEN}, clock=Clock())
    gateway.snapshot()
    network[IP[DEN]].online = True
    gateway.load([(uuid, ip) for uuid, ip, _, _ in HOME])
    assert gateway.snapshot().rooms[DEN].online


def test_command_to_a_down_speaker_still_tries_it(network):
    gateway = _gateway(network, offline={DEN}, clock=Clock())
    gateway.snapshot()
    den = network[IP[DEN]]
    den.calls.clear()
    with pytest.raises(SpeakerUnreachable):
        gateway.set_mute(DEN, True)
    assert den.calls == ["mute"]


def test_command_that_reaches_a_down_speaker_ends_its_window(network):
    gateway = _gateway(network, offline={DEN}, clock=Clock())
    gateway.snapshot()
    network[IP[DEN]].online = True
    gateway.set_volume(DEN, 5)
    assert gateway.snapshot().rooms[DEN].online


def test_command_that_fails_starts_a_window(network):
    gateway = _gateway(network, clock=Clock())
    den = network[IP[DEN]]
    den.online = False  # unplugged after the last snapshot
    with pytest.raises(SpeakerUnreachable):
        gateway.set_mute(DEN, True)
    den.calls.clear()
    assert not gateway.snapshot().rooms[DEN].online
    assert den.calls == []


# -- renaming a room ---------------------------------------------------------------------------


def _zone_args(name: str, icon: str = ICON, configuration: str = "1") -> list[tuple[str, str]]:
    """SetZoneAttributes' explicit arguments."""
    return [
        ("DesiredZoneName", name),
        ("DesiredIcon", icon),
        ("DesiredConfiguration", configuration),
    ]


def test_rename_room_keeps_the_speakers_icon_and_configuration(network):
    gateway = _gateway(network)
    gateway.snapshot()
    den = network[IP[DEN]]
    den.icon, den.configuration = "x-rincon-roomicon:den", "7"
    den.calls.clear()
    gateway.rename_room(DEN, "Study")
    assert den.sent == [("SetZoneAttributes", _zone_args("Study", "x-rincon-roomicon:den", "7"))]
    assert den.calls == ["GetZoneAttributes", "SetZoneAttributes"]  # nothing else is asked
    assert den.zone_name == "Study"


def test_rename_a_stereo_pair_renames_both_speakers(network):
    gateway = _gateway(network)
    gateway.snapshot()
    left, right = network[IP[KITCHEN]], network[IP[KITCHEN_R]]
    right.configuration = "2"
    gateway.rename_room(KITCHEN, "Cafe")
    assert left.sent == [("SetZoneAttributes", _zone_args("Cafe"))]
    assert right.sent == [("SetZoneAttributes", _zone_args("Cafe", configuration="2"))]


def test_rename_reaches_the_partner_at_its_address_in_the_latest_topology(network):
    # DHCP moved the pair's right channel from its cached .25 to .98; the topology knows.
    moved = (
        f'<ZoneGroupMember UUID="{KITCHEN_R}" ZoneName="Kitchen" Invisible="1"'
        ' Location="http://192.168.1.98:1400/xml/device_description.xml"/>'
    )
    topology = _zgs((KITCHEN, _member(KITCHEN) + moved))
    gateway = _gateway(network, [HOME[2], HOME[4]], topology)
    network["192.168.1.98"] = FakeZone(True, topology, "Sonos Play:5", KITCHEN_R, "Kitchen")
    gateway.snapshot()
    gateway.rename_room(KITCHEN, "Cafe")
    assert network["192.168.1.98"].sent == [("SetZoneAttributes", _zone_args("Cafe"))]
    assert network[IP[KITCHEN_R]].sent == []


def test_rename_before_the_first_reading_still_renames_the_whole_pair(network):
    gateway = _gateway(network)
    gateway.rename_room(KITCHEN, "Cafe")
    assert network[IP[KITCHEN]].zone_name == network[IP[KITCHEN_R]].zone_name == "Cafe"


def test_rename_with_the_partner_unplugged_changes_nothing_and_names_the_room(network):
    gateway = _gateway(network)
    gateway.snapshot()
    network[IP[KITCHEN_R]].online = False
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.rename_room(KITCHEN, "Cafe")
    assert e.value.room_name == "Kitchen"
    assert network[IP[KITCHEN]].sent == []  # every speaker is read before any is renamed


def test_a_rename_the_partner_refuses_names_the_first_speaker_back(network, caplog):
    gateway = _gateway(network)
    gateway.snapshot()
    left, right = network[IP[KITCHEN]], network[IP[KITCHEN_R]]
    right.refuse["SetZoneAttributes"] = SoCoUPnPException("UPnP Error 402", "402", "<x/>")
    with pytest.raises(NotSupported):
        gateway.rename_room(KITCHEN, "Cafe")
    assert left.sent == [
        ("SetZoneAttributes", _zone_args("Cafe")),
        ("SetZoneAttributes", _zone_args("Kitchen")),  # back as it was: the pair keeps one name
    ]
    assert left.zone_name == right.zone_name == "Kitchen"


def test_a_rename_the_speaker_refuses_is_not_supported(network):
    gateway = _gateway(network)
    network[IP[DEN]].refuse["SetZoneAttributes"] = SoCoUPnPException(
        "UPnP Error 402", "402", "<x/>"
    )
    with pytest.raises(NotSupported):
        gateway.rename_room(DEN, "Study")
    assert network[IP[DEN]].zone_name == "Den"


@pytest.mark.parametrize("reply", [{"CurrentZoneName": "Den"}, True], ids=["without-icon", "empty"])
def test_rename_with_unreadable_zone_attributes_is_a_speaker_error_and_sets_nothing(network, reply):
    gateway = _gateway(network)
    den = network[IP[DEN]]
    den.deviceProperties.GetZoneAttributes = lambda args: reply  # SoCo gives True for no values
    with pytest.raises(SpeakerError) as e:
        gateway.rename_room(DEN, "Study")
    assert e.value.room_name == "Den"
    assert den.sent == []


def test_rename_an_unknown_room_or_a_stereo_partner_contacts_nobody(network):
    gateway = _gateway(network)
    gateway.snapshot()
    for zone in network.values():
        zone.calls.clear()
    for uuid in ("RINCON_NOPE", KITCHEN_R):  # a stereo partner is part of a room, not a room
        with pytest.raises(UnknownRoom):
            gateway.rename_room(uuid, "Cafe")
    assert all(zone.calls == [] for zone in network.values())


def test_a_rename_that_cannot_be_named_back_is_partly_renamed(network, caplog):
    gateway = _gateway(network)
    gateway.snapshot()
    left, right = network[IP[KITCHEN]], network[IP[KITCHEN_R]]
    right.refuse["SetZoneAttributes"] = SoCoUPnPException("UPnP Error 402", "402", "<x/>")
    set_left = left.deviceProperties.SetZoneAttributes

    def set_once(args):  # the left speaker takes the name, then is unplugged
        set_left(args)
        left.online = False

    left.deviceProperties.SetZoneAttributes = set_once
    with pytest.raises(PartlyRenamed) as e:
        gateway.rename_room(KITCHEN, "Cafe")
    assert isinstance(e.value, SpeakerError) and e.value.room_name == "Kitchen"
    assert isinstance(e.value.__cause__, NotSupported)  # what went wrong first
    assert (left.zone_name, right.zone_name) == ("Cafe", "Kitchen")
    assert "Kitchen" in caplog.text


def test_rename_leaves_alone_a_speaker_folded_in_by_a_name_it_no_longer_has(network, caplog):
    # With no channel map to go by (as for a satellite), the hub folds by name: Patio, renamed
    # "Kitchen" while grouped with Kitchen, gets the invisible speaker named Kitchen, as the room
    # listed last of those so named. Then Kitchen was renamed in the Sonos app, and the hub
    # hasn't read the house since.
    caplog.set_level(logging.INFO, logger="sonos_hub.soco_gateway")
    patio_ip = IP[PATIO]
    patio_named_kitchen = (
        f'<ZoneGroupMember UUID="{PATIO}" ZoneName="Kitchen"'
        f' Location="http://{patio_ip}:1400/xml/device_description.xml"/>'
    )
    topology = _zgs(
        (KITCHEN, _member(KITCHEN) + patio_named_kitchen + _member(KITCHEN_R, INVISIBLE))
    )
    known = [HOME[2], (PATIO, patio_ip, "Kitchen", "Sonos Connect:Amp"), HOME[4]]
    gateway = _gateway(network, known, topology)
    assert gateway.snapshot().rooms[PATIO].member_uuids == (PATIO, KITCHEN_R)
    right = network[IP[KITCHEN_R]]
    network[IP[KITCHEN]].zone_name = right.zone_name = "Cafe"

    gateway.rename_room(PATIO, "Garden")
    assert network[patio_ip].sent == [("SetZoneAttributes", _zone_args("Garden"))]
    assert right.sent == [] and right.zone_name == "Cafe"
    assert "left a speaker named otherwise alone" in caplog.text


def test_a_room_renamed_like_a_stereo_pair_never_renames_the_pair(network):
    # Patio is renamed "Kitchen" while grouped with the Kitchen pair, then renamed again. The
    # pair's channel map keeps its right channel in Kitchen, so Patio's renames never reach it.
    def topology(patio_name: str) -> str:
        right = _member(KITCHEN_R, INVISIBLE + PAIR)
        return _zgs((KITCHEN, _member(KITCHEN, PAIR) + _member(PATIO, name=patio_name) + right))

    gateway = _gateway(network, [HOME[2], HOME[3], HOME[4]], topology("Patio"))
    gateway.snapshot()
    gateway.rename_room(PATIO, "Kitchen")
    for zone in network.values():
        zone.topology = topology("Kitchen")  # as the speakers now report it
    state = gateway.snapshot()
    assert state.rooms[PATIO].member_uuids == (PATIO,)
    assert state.rooms[KITCHEN].member_uuids == (KITCHEN, KITCHEN_R)
    gateway.rename_room(PATIO, "Garden")
    assert network[IP[KITCHEN]].sent == network[IP[KITCHEN_R]].sent == []
    assert network[IP[PATIO]].zone_name == "Garden"


def test_a_pair_with_two_names_is_one_room_and_a_rename_names_both(network):
    # Left with two names (a rename that failed part way): its channel map still holds it.
    right = _member(KITCHEN_R, INVISIBLE + PAIR, name="Cafe")
    gateway = _gateway(network, [HOME[2], HOME[4]], _zgs((KITCHEN, _member(KITCHEN, PAIR) + right)))
    network[IP[KITCHEN_R]].zone_name = "Cafe"
    state = gateway.snapshot()
    assert list(state.rooms) == [KITCHEN]
    assert state.rooms[KITCHEN].member_uuids == (KITCHEN, KITCHEN_R)
    gateway.rename_room(KITCHEN, "Kitchen")  # the name guard is for speakers folded by name
    assert network[IP[KITCHEN_R]].zone_name == "Kitchen"


def test_a_stereo_half_missing_from_topology_joins_its_pair_by_channel_map(network):
    # Unplugged, and dropped from the topology; the store has it under an old name.
    known = [HOME[2], (KITCHEN_R, IP[KITCHEN_R], "Cafe", "Sonos Play:5")]
    topology = _zgs((KITCHEN, _member(KITCHEN, PAIR)))
    state = _gateway(network, known, topology, offline={KITCHEN_R}).snapshot()
    assert list(state.rooms) == [KITCHEN]
    assert state.rooms[KITCHEN].member_uuids == (KITCHEN, KITCHEN_R)


def test_renames_go_one_at_a_time(network):
    gateway = _gateway(network)
    gateway.snapshot()
    left = network[IP[KITCHEN]]
    read_left = left.deviceProperties.GetZoneAttributes
    reading, go_on = threading.Event(), threading.Event()

    def slow_first_read(args):
        reading.set()
        assert go_on.wait(5)
        return read_left(args)

    left.deviceProperties.GetZoneAttributes = slow_first_read
    first = threading.Thread(target=gateway.rename_room, args=(KITCHEN, "Cafe"))
    first.start()
    assert reading.wait(5)
    left.deviceProperties.GetZoneAttributes = read_left
    second = threading.Thread(target=gateway.rename_room, args=(KITCHEN, "Study"))
    second.start()
    time.sleep(0.1)
    try:
        assert network[IP[KITCHEN_R]].calls == []  # the second waits: it reads nothing yet
    finally:
        go_on.set()
    first.join(5)
    second.join(5)
    assert [args[0][1] for _, args in network[IP[KITCHEN_R]].sent] == ["Cafe", "Study"]
    assert left.zone_name == network[IP[KITCHEN_R]].zone_name == "Study"


# -- play modes and the sleep timer ------------------------------------------------------------
# A group's, kept by its coordinator's AVTransport: read with every snapshot, one action each.

INSTANCE = ("InstanceID", 0)
MODE_READS = [
    ("GetTransportSettings", [INSTANCE]),
    ("GetCrossfadeMode", [INSTANCE]),
    ("GetRemainingSleepTimerDuration", [INSTANCE]),
]
PLAY_MODES = [  # AVTransport's PlayMode for each (shuffle, repeat)
    ("NORMAL", False, "off"),
    ("REPEAT_ALL", False, "all"),
    ("REPEAT_ONE", False, "one"),
    ("SHUFFLE_NOREPEAT", True, "off"),
    ("SHUFFLE", True, "all"),
    ("SHUFFLE_REPEAT_ONE", True, "one"),
]


def test_a_reading_has_each_groups_play_modes_from_its_coordinator_only(network):
    gateway = _gateway(network)
    living = network[IP[LIVING]]
    living.modes = {
        "PlayMode": "SHUFFLE",
        "CrossfadeMode": "1",
        "RemainingSleepTimerDuration": "0:29:41",
    }
    living_group, patio_group = gateway.snapshot().groups
    assert (living_group.shuffle, living_group.repeat) == (True, "all")
    assert (living_group.crossfade, living_group.sleep_remaining_s) == (True, 29 * 60 + 41)
    assert (patio_group.shuffle, patio_group.repeat) == (False, "off")
    assert (patio_group.crossfade, patio_group.sleep_remaining_s) == (False, None)  # no timer
    assert living.modes_asked == MODE_READS  # one read each, with explicit arguments
    assert network[IP[DEN]].modes_asked == [] and network[IP[KITCHEN]].modes_asked == []


@pytest.mark.parametrize(("mode", "shuffle", "repeat"), PLAY_MODES)
def test_each_play_mode_reads_as_its_shuffle_and_repeat(network, mode, shuffle, repeat):
    gateway = _gateway(network)
    network[IP[PATIO]].modes["PlayMode"] = mode
    group = gateway.snapshot().groups[1]
    assert (group.shuffle, group.repeat) == (shuffle, repeat)


def test_a_group_reads_its_position_length_and_queue_place_when_its_track_is_read(network):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.transport = "PLAYING"
    patio.track = NO_TRACK | {
        "position": "0:01:02",
        "duration": "0:02:41",
        "playlist_position": "3",
    }
    patio.media = {"uri": f"x-rincon-queue:{PATIO}#0", "channel": ""}
    before = time.time()
    group = gateway.snapshot().groups[1]
    after = time.time()
    assert (group.position_s, group.duration_s, group.queue_position) == (62, 161, 3)
    assert group.position_at is not None and before <= group.position_at <= after


def test_a_group_whose_track_cant_be_read_has_no_position(network):
    gateway = _gateway(network)
    network[IP[PATIO]].refuse["GetPositionInfo"] = SoCoException("unparseable reply")
    group = gateway.snapshot().groups[1]
    assert (group.position_s, group.duration_s, group.position_at, group.queue_position) == (
        None,
    ) * 4


@pytest.mark.parametrize(
    ("left", "seconds"), [("00:30:00", 1800), ("1:30:00", 5400), ("0:00:07", 7), ("", None)]
)
def test_the_sleep_timer_reads_as_the_seconds_left(network, left, seconds):
    gateway = _gateway(network)
    network[IP[PATIO]].modes["RemainingSleepTimerDuration"] = left
    assert gateway.snapshot().groups[1].sleep_remaining_s == seconds


@pytest.mark.parametrize(
    ("action", "key", "unknown"),
    [
        ("GetTransportSettings", "PlayMode", ("shuffle", "repeat")),
        ("GetCrossfadeMode", "CrossfadeMode", ("crossfade",)),
        ("GetRemainingSleepTimerDuration", "RemainingSleepTimerDuration", ("sleep_remaining_s",)),
    ],
)
@pytest.mark.parametrize("failure", ["refused", "garbled"])
def test_a_play_mode_the_speaker_refuses_or_garbles_is_unknown_and_the_rest_is_read(
    network, action, key, unknown, failure
):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.transport = "PLAYING"
    patio.modes |= {
        "PlayMode": "REPEAT_ONE",
        "CrossfadeMode": "1",
        "RemainingSleepTimerDuration": "0:10:00",
    }
    if failure == "refused":
        patio.refuse[action] = SoCoUPnPException("UPnP Error 402", "402", "<x/>")
    else:
        patio.modes[key] = "PARTY:1:2:3"
    state = gateway.snapshot()
    group = state.groups[1]
    read = {"shuffle": False, "repeat": "one", "crossfade": True, "sleep_remaining_s": 600}
    assert {field: getattr(group, field) for field in read} == read | dict.fromkeys(unknown)
    assert group.transport == "PLAYING" and state.rooms[PATIO].online


def test_an_unreachable_coordinator_costs_its_play_modes_no_request(network):
    state = _gateway(network, offline={PATIO}).snapshot()
    group = state.groups[1]
    assert (group.shuffle, group.repeat, group.crossfade, group.sleep_remaining_s) == (None,) * 4
    assert network[IP[PATIO]].calls == ["GetTransportInfo"]  # the one timeout


@pytest.mark.parametrize(("mode", "shuffle", "repeat"), PLAY_MODES)
def test_set_play_mode_sends_shuffle_and_repeat_as_one_play_mode(network, mode, shuffle, repeat):
    gateway = _gateway(network)
    gateway.set_play_mode(PATIO, shuffle, repeat)
    patio = network[IP[PATIO]]
    assert patio.sent == [("SetPlayMode", [INSTANCE, ("NewPlayMode", mode)])]
    assert patio.calls == ["SetPlayMode"]  # no household or topology lookup first


def test_play_modes_crossfade_and_sleep_go_to_the_groups_coordinator(network):
    gateway = _gateway(network)
    gateway.snapshot()
    gateway.set_play_mode(DEN, True, "off")
    gateway.set_crossfade(KITCHEN, True)
    gateway.set_crossfade(LIVING, False)
    gateway.set_sleep_timer(DEN, 30)
    assert network[IP[LIVING]].sent == [
        ("SetPlayMode", [INSTANCE, ("NewPlayMode", "SHUFFLE_NOREPEAT")]),
        ("SetCrossfadeMode", [INSTANCE, ("CrossfadeMode", "1")]),
        ("SetCrossfadeMode", [INSTANCE, ("CrossfadeMode", "0")]),
        ("ConfigureSleepTimer", [INSTANCE, ("NewSleepTimerDuration", "00:30:00")]),
    ]
    assert network[IP[DEN]].sent == [] and network[IP[KITCHEN]].sent == []
    group = gateway.snapshot().groups[0]
    assert (group.shuffle, group.repeat, group.crossfade) == (True, "off", False)


@pytest.mark.parametrize(
    ("minutes", "duration"),
    [(1, "00:01:00"), (15, "00:15:00"), (90, "01:30:00"), (180, "03:00:00"), (None, "")],
)
def test_a_sleep_timer_is_sent_as_its_length_and_none_cancels_it(network, minutes, duration):
    gateway = _gateway(network)
    gateway.set_sleep_timer(PATIO, minutes)
    assert network[IP[PATIO]].sent == [
        ("ConfigureSleepTimer", [INSTANCE, ("NewSleepTimerDuration", duration)])
    ]


@pytest.mark.parametrize(
    "call",
    [
        lambda g: g.set_play_mode(PATIO, 1, "all"),
        lambda g: g.set_play_mode(PATIO, None, "off"),
        lambda g: g.set_play_mode(PATIO, True, "both"),
        lambda g: g.set_play_mode(PATIO, False, None),
        lambda g: g.set_crossfade(PATIO, "1"),
        lambda g: g.set_crossfade(PATIO, None),
        lambda g: g.set_sleep_timer(PATIO, 0),
        lambda g: g.set_sleep_timer(PATIO, 181),
        lambda g: g.set_sleep_timer(PATIO, True),
        lambda g: g.set_sleep_timer(PATIO, 1.5),
        lambda g: g.set_sleep_timer(PATIO, "30"),
    ],
)
def test_play_modes_out_of_range_are_a_value_error_and_send_nothing(network, call):
    gateway = _gateway(network)
    with pytest.raises(ValueError):
        call(gateway)
    assert network[IP[PATIO]].calls == []


@pytest.mark.parametrize(
    "call",
    [
        lambda g: g.set_play_mode(PATIO, True, "all"),
        lambda g: g.set_crossfade(PATIO, True),
        lambda g: g.set_sleep_timer(PATIO, 15),
    ],
)
def test_a_play_mode_the_speaker_refuses_is_not_supported(network, call):
    # As on a stream: a radio station has no shuffle or repeat.
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    for action in ("SetPlayMode", "SetCrossfadeMode", "ConfigureSleepTimer"):
        patio.refuse[action] = SoCoUPnPException("UPnP Error 712", "712", "<x/>")
    with pytest.raises(NotSupported):
        call(gateway)


def test_play_modes_for_an_unplugged_coordinator_name_it(network):
    gateway = _gateway(network, offline={PATIO})
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.set_sleep_timer(PATIO, None)
    assert e.value.room_name == "Patio"


def test_shuffle_or_repeat_on_a_stream_is_refused_without_asking_the_speaker(network):
    # As the fake does: a stream has neither, whatever the speaker would answer.
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.media = {"uri": "x-rincon-mp3radio://example.com/stream", "channel": "Example FM"}
    gateway.snapshot()
    with pytest.raises(NotSupported):
        gateway.set_play_mode(PATIO, True, "off")
    gateway.set_crossfade(PATIO, True)  # a stream crossfades
    assert [action for action, _ in patio.sent] == ["SetCrossfadeMode"]


def test_shuffle_on_the_queue_is_sent(network):
    gateway = _gateway(network)
    network[IP[PATIO]].media = {"uri": f"x-rincon-queue:{PATIO}#0", "channel": "Example FM"}
    gateway.snapshot()
    gateway.set_play_mode(PATIO, True, "off")
    assert network[IP[PATIO]].sent == [
        ("SetPlayMode", [INSTANCE, ("NewPlayMode", "SHUFFLE_NOREPEAT")])
    ]


# -- stereo pairs --------------------------------------------------------------------------------

# Every room on its own: Living Room and Den (two Play:3s), the Kitchen stereo pair (two Play:5s,
# by their channel map), and Patio (a Connect:Amp).
PAIRED = INVISIBLE + PAIR
APART = _zgs(
    (LIVING, _member(LIVING)),
    (DEN, _member(DEN)),
    (KITCHEN, _member(KITCHEN, PAIR) + _member(KITCHEN_R, PAIRED)),
    (PATIO, _member(PATIO)),
)
BOND = ("AddBondedZones", [("ChannelMapSet", f"{LIVING}:LF,LF;{DEN}:RF,RF")])
UNBOND = ("RemoveBondedZones", [("ChannelMapSet", ""), ("KeepGrouped", "0")])


def _sent(network) -> dict[str, list]:
    """What each speaker was sent, by uuid; only those sent something."""
    return {uuid: network[ip].sent for uuid, ip in IP.items() if ip in network and network[ip].sent}


def test_a_snapshot_shows_a_stereo_pair_by_its_channel_map(network):
    state = _gateway(network, topology=APART).snapshot()
    assert state.rooms[KITCHEN].stereo_pair is True
    assert state.rooms[KITCHEN].member_uuids == (KITCHEN, KITCHEN_R)
    assert not any(state.rooms[uuid].stereo_pair for uuid in (LIVING, DEN, PATIO))


def test_create_stereo_pair_bonds_the_right_speaker_to_the_left_one(network):
    gateway = _gateway(network, topology=APART)
    gateway.create_stereo_pair(LIVING, DEN)
    assert _sent(network) == {LIVING: [BOND]}  # as SoCo's create_stereo_pair sends it


def test_either_room_can_be_the_left_speaker(network):
    gateway = _gateway(network, topology=APART)
    gateway.create_stereo_pair(DEN, LIVING)
    channels = [("ChannelMapSet", f"{DEN}:LF,LF;{LIVING}:RF,RF")]
    assert _sent(network) == {DEN: [("AddBondedZones", channels)]}


def test_pairing_checks_the_house_as_it_is_now(network):
    gateway = _gateway(network)
    gateway.snapshot()  # Living Room and Den grouped, as the hub last saw them
    for zone in network.values():
        zone.topology = APART  # ungrouped since, in the Sonos app
    gateway.create_stereo_pair(LIVING, DEN)
    assert _sent(network) == {LIVING: [BOND]}


@pytest.mark.parametrize(
    ("topology", "offline", "left", "right", "reason"),
    [
        (
            APART,
            (),
            LIVING,
            PATIO,
            (
                "Living Room is a Sonos Play:3 and Patio a Sonos Connect:Amp: only speakers of the "
                "same model pair"
            ),
        ),
        (APART, {DEN}, LIVING, DEN, "Den is offline"),
        (APART, (), KITCHEN, LIVING, "Kitchen already has more than one speaker"),
        (TOPOLOGY, (), LIVING, DEN, "Living Room is grouped with other rooms: ungroup it first"),
        (TOPOLOGY, (), PATIO, DEN, "Den is grouped with other rooms: ungroup it first"),
    ],
    ids=["models", "offline", "paired", "grouped", "grouped-right"],
)
def test_rooms_that_cannot_pair_are_refused_with_the_reason_and_nothing_is_sent(
    network, topology, offline, left, right, reason
):
    gateway = _gateway(network, topology=topology, offline=offline)
    with pytest.raises(CannotPair) as e:
        gateway.create_stereo_pair(left, right)
    assert e.value.reason == reason
    assert isinstance(e.value, NotSupported)  # a 409
    assert _sent(network) == {}


def test_a_room_the_hub_knows_no_model_of_cannot_pair(network):
    known = [(u, ip, name, "" if u == DEN else model) for u, ip, name, model in HOME]
    gateway = _gateway(network, known=known, topology=APART)
    with pytest.raises(CannotPair) as e:
        gateway.create_stereo_pair(LIVING, DEN)
    assert e.value.reason == "The hub doesn't know which model Den is"
    assert _sent(network) == {}


def test_pairing_a_room_with_itself_or_an_unknown_room_sends_nothing(network):
    gateway = _gateway(network, topology=APART)
    with pytest.raises(ValueError):
        gateway.create_stereo_pair(LIVING, LIVING)
    for left, right in [(LIVING, "RINCON_NOPE"), ("RINCON_NOPE", DEN), (LIVING, KITCHEN_R)]:
        with pytest.raises(UnknownRoom):  # a stereo partner is no room of its own
            gateway.create_stereo_pair(left, right)
    assert _sent(network) == {}


@pytest.mark.parametrize(
    ("call", "action", "reason"),
    [
        (lambda g: g.create_stereo_pair(LIVING, DEN), "AddBondedZones", "pair"),
        (lambda g: g.separate_stereo_pair(KITCHEN), "RemoveBondedZones", "separate"),
    ],
    ids=["pair", "separate"],
)
def test_a_pairing_the_speakers_refuse_says_so(network, call, action, reason):
    gateway = _gateway(network, topology=APART)
    for zone in network.values():
        zone.refuse[action] = SoCoUPnPException("UPnP Error 800", "800", "")
    with pytest.raises(CannotPair) as e:
        call(gateway)
    assert e.value.reason == f"The speakers refused to {reason}"
    assert _sent(network) == {}


def test_separate_stereo_pair_unbonds_it_on_its_left_speaker(network):
    gateway = _gateway(network, topology=APART)
    network[IP[KITCHEN_R]].zone_name = "Cafe"  # the right speaker has a name of its own
    assert gateway.separate_stereo_pair(KITCHEN) == Separated(KITCHEN_R, "Cafe", False)
    assert _sent(network) == {KITCHEN: [UNBOND]}  # as SoCo's separate_stereo_pair sends it


@pytest.mark.parametrize(
    ("names", "name"),
    [
        ({KITCHEN_R: "Cafe"}, "Cafe"),  # its name before it was paired
        ({}, "Kitchen 2"),  # none remembered
        ({KITCHEN_R: "patio"}, "Kitchen 2"),  # another room has it now, in any case
        ({DEN: "Cafe"}, "Kitchen 2"),  # another speaker's
    ],
    ids=["remembered", "none", "taken", "another-speakers"],
)
def test_a_right_speaker_left_with_the_pairs_name_is_renamed_keeping_its_icon(network, names, name):
    gateway = _gateway(network, topology=APART)  # both Kitchen speakers are called "Kitchen"
    right = network[IP[KITCHEN_R]]
    right.icon, right.configuration = "x-rincon-roomicon:kitchen", "7"
    assert gateway.separate_stereo_pair(KITCHEN, names) == Separated(KITCHEN_R, name, False)
    zone_args = _zone_args(name, "x-rincon-roomicon:kitchen", "7")
    assert _sent(network) == {KITCHEN: [UNBOND], KITCHEN_R: [("SetZoneAttributes", zone_args)]}
    assert right.calls.index("GetZoneAttributes") < right.calls.index("SetZoneAttributes")


def test_a_right_speaker_that_refuses_its_new_name_keeps_the_pairs_and_the_pair_is_separated(
    network, caplog
):
    gateway = _gateway(network, topology=APART)
    network[IP[KITCHEN_R]].refuse["SetZoneAttributes"] = SoCoUPnPException("UPnP 402", "402", "")
    assert gateway.separate_stereo_pair(KITCHEN, {KITCHEN_R: "Cafe"}) == Separated(
        KITCHEN_R, "Kitchen", True
    )
    assert _sent(network) == {KITCHEN: [UNBOND]}
    assert "kept the stereo pair's name" in caplog.text


def test_a_right_speaker_that_does_not_answer_after_the_separation_is_named_by_nobody(network):
    gateway = _gateway(network, topology=APART)
    network[IP[KITCHEN_R]].online = False
    assert gateway.separate_stereo_pair(KITCHEN, {KITCHEN_R: "Cafe"}) == Separated(
        KITCHEN_R, None, False
    )
    assert _sent(network) == {KITCHEN: [UNBOND]}


@pytest.mark.parametrize(
    ("topology", "room", "name"),
    [(APART, PATIO, "Patio"), (TOPOLOGY, KITCHEN, "Kitchen")],  # the latter folded by its name
    ids=["one-speaker", "no-channel-map"],
)
def test_separating_a_room_that_is_no_stereo_pair_is_refused(network, topology, room, name):
    gateway = _gateway(network, topology=topology)
    with pytest.raises(CannotPair) as e:
        gateway.separate_stereo_pair(room)
    assert e.value.reason == f"{name} isn't a stereo pair"
    assert _sent(network) == {}


def test_separating_an_unknown_room_or_an_unplugged_pair(network):
    gateway = _gateway(network, topology=APART)
    with pytest.raises(UnknownRoom):
        gateway.separate_stereo_pair(KITCHEN_R)
    network[IP[KITCHEN]].online = False
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.separate_stereo_pair(KITCHEN)
    assert e.value.room_name == "Kitchen"


# -- room settings -----------------------------------------------------------------------------

# The autoplay actions' Source as the hub sends it. Which value the Sonos app sends is undocumented
# (see gateway.AUTOPLAY_VERIFIED): these tests pin what the hub does, not what the app does.
SOURCE = ("Source", "")
READ_SETTINGS = [
    ("GetBass", [INSTANCE]),
    ("GetTreble", [INSTANCE]),
    ("GetLoudness", [INSTANCE, ("Channel", "Master")]),
    ("GetVolume", [INSTANCE, ("Channel", "LF")]),
    ("GetVolume", [INSTANCE, ("Channel", "RF")]),
    ("GetLEDState", []),
    ("GetButtonLockState", []),
]
LINE_IN_ACTIONS = {
    "GetAudioInputAttributes",
    "SetAudioInputAttributes",
    "GetLineInLevel",
    "SetLineInLevel",
}
PAIRED = _zgs((KITCHEN, _member(KITCHEN, PAIR) + _member(KITCHEN_R, INVISIBLE + PAIR)))
AUTOPLAY_ACTIONS = {
    f"{verb}{what}"
    for verb in ("Get", "Set")
    for what in ("AutoplayRoomUUID", "AutoplayVolume", "UseAutoplayVolume", "AutoplayLinkedZones")
}


@pytest.fixture
def autoplay(monkeypatch):
    """As once the owner has checked the autoplay actions' Source against the Sonos app."""
    monkeypatch.setattr(gateway_module, "AUTOPLAY_VERIFIED", True)


@pytest.fixture
def no_autoplay(monkeypatch):
    """As until then: set here, so the tests of it still hold once the constant is flipped."""
    monkeypatch.setattr(gateway_module, "AUTOPLAY_VERIFIED", False)


def test_a_reading_of_the_house_asks_for_no_settings(network):
    gateway = _gateway(network)
    network[IP[PATIO]].line_in = True
    gateway.snapshot()
    for zone in network.values():
        assert zone.asked == [] and zone.description_timeouts == []


def test_lists_line_in_by_the_audio_in_service_only():
    assert not lists_line_in(PLAY3_DESCRIPTION.encode())  # VirtualLineIn is no socket
    with_audio_in = PLAY3_DESCRIPTION.replace(
        "<serviceList>", "<serviceList>" + AUDIO_IN_SERVICE, 1
    )
    assert lists_line_in(with_audio_in.encode())


def test_room_settings_are_read_from_the_rooms_speaker_with_explicit_args(network):
    gateway = _gateway(network)
    den = network[IP[DEN]]
    den.settings |= {
        "CurrentBass": "-3",
        "CurrentTreble": "4",
        "CurrentLoudness": "0",
        "LF": "100",
        "RF": "60",
        "CurrentLEDState": "Off",
        "CurrentButtonLockState": "On",
    }
    assert gateway.room_settings(DEN) == RoomSettings(-3, 4, False, -40, False, True, None)
    assert den.asked == READ_SETTINGS
    assert den.description_timeouts == [3]  # bounded like every request
    assert not LINE_IN_ACTIONS & set(den.calls)  # a Play:3 has no line-in to ask about


@pytest.mark.parametrize(
    ("left", "right", "balance"),
    [
        ("100", "100", 0),
        ("100", "0", -100),
        ("0", "100", 100),
        ("100", "75", -25),
        ("75", "100", 25),
    ],
)
def test_balance_is_the_right_channels_volume_less_the_lefts(network, left, right, balance):
    gateway = _gateway(network)
    network[IP[DEN]].settings |= {"LF": left, "RF": right}
    assert gateway.room_settings(DEN).balance == balance


def test_room_settings_of_a_speaker_with_a_line_in(network, autoplay):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.line_in = True
    patio.settings["CurrentVolume"] = "35"  # kept for autoplay, which leaves the volume alone
    assert gateway.room_settings(PATIO).line_in == LineIn(
        "Audio Component", 4, None, None, False, 35
    )
    assert patio.asked[len(READ_SETTINGS) :] == [
        ("GetAudioInputAttributes", []),
        ("GetLineInLevel", []),
        ("GetAutoplayRoomUUID", [SOURCE]),
        ("GetAutoplayVolume", [SOURCE]),  # whether autoplay sets it or not
        ("GetUseAutoplayVolume", [SOURCE]),
        ("GetAutoplayLinkedZones", [SOURCE]),
    ]
    patio.settings |= {
        "RoomUUID": LIVING,
        "UseVolume": "1",
        "IncludeLinkedZones": "1",
        "CurrentLeftLineInLevel": "9",
    }
    assert gateway.room_settings(PATIO).line_in == LineIn(
        "Audio Component", 9, LIVING, 35, True, 35
    )


def test_until_autoplay_is_verified_it_is_neither_read_nor_written(network, no_autoplay):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.line_in = True
    assert gateway.room_settings(PATIO).line_in == LineIn(
        "Audio Component", 4, None, None, None, None
    )
    for changes in (
        {"autoplay_room_uuid": LIVING},
        {"autoplay_volume": None},
        {"autoplay_include_linked": False},
    ):
        with pytest.raises(NotSupported):
            gateway.update_room_settings(PATIO, {"bass": 1, "line_in": {"level": 5} | changes})
    assert not AUTOPLAY_ACTIONS & set(patio.calls)
    assert patio.sent == []  # not even the bass or the level


def test_whether_a_speaker_has_a_line_in_is_read_once(network):
    gateway = _gateway(network)
    network[IP[PATIO]].line_in = True
    gateway.room_settings(PATIO)
    gateway.room_settings(PATIO)
    gateway.update_room_settings(PATIO, {"line_in": {"level": 5}})
    assert network[IP[PATIO]].description_timeouts == [3]


def test_room_settings_of_an_unknown_room_or_a_stereo_partner_contact_nobody(network):
    gateway = _gateway(network)
    gateway.snapshot()
    for zone in network.values():
        zone.calls.clear()
    for uuid in ("RINCON_NOPE", KITCHEN_R):
        with pytest.raises(UnknownRoom):
            gateway.room_settings(uuid)
        with pytest.raises(UnknownRoom):
            gateway.update_room_settings(uuid, {"bass": 1})
    assert all(zone.calls == [] for zone in network.values())


def test_room_settings_of_an_unplugged_room_name_it(network):
    gateway = _gateway(network, offline={DEN})
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.room_settings(DEN)
    assert e.value.room_name == "Den"
    with pytest.raises(SpeakerUnreachable):
        gateway.update_room_settings(DEN, {"bass": 1})


@pytest.mark.parametrize(
    "reply",
    [
        {"CurrentBass": "loud"},
        {"CurrentLoudness": "maybe"},
        {"CurrentLEDState": "Dim"},
        {"CurrentButtonLockState": ""},
        {"RF": "x"},
    ],
    ids=lambda r: next(iter(r)),
)
def test_room_settings_that_cannot_be_read_are_a_speaker_error(network, reply):
    gateway = _gateway(network)
    network[IP[DEN]].settings |= reply
    with pytest.raises(SpeakerError) as e:
        gateway.room_settings(DEN)
    assert e.value.room_name == "Den"


@pytest.mark.parametrize("action", ["GetBass", "GetLEDState", "GetAutoplayRoomUUID"])
def test_a_settings_reply_without_values_is_a_speaker_error(network, autoplay, action):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.line_in = True
    service = patio.renderingControl if action == "GetBass" else patio.deviceProperties
    setattr(service, action, lambda args: True)  # SoCo gives True for a reply without values
    with pytest.raises(SpeakerError):
        gateway.room_settings(PATIO)


@pytest.mark.parametrize("content", [b"<root", b"<html>Not Found</html>"])
def test_a_device_description_that_cannot_be_read_is_a_speaker_error(network, content):
    gateway = _gateway(network)
    den = network[IP[DEN]]
    reply = den.description(3)
    den.description = lambda timeout: SimpleNamespace(
        status_code=200, content=content, raise_for_status=reply.raise_for_status
    )
    with pytest.raises(SpeakerError):
        gateway.room_settings(DEN)


def test_a_device_description_refused_by_http_is_a_speaker_error(network):
    gateway = _gateway(network)

    def not_found():
        raise HTTPError("404 Client Error: Not Found")

    network[IP[DEN]].description = lambda timeout: SimpleNamespace(
        status_code=404, content=b"", raise_for_status=not_found
    )
    with pytest.raises(SpeakerError):  # it answered: not unreachable
        gateway.room_settings(DEN)


def test_settings_are_written_with_explicit_args_and_read_back(network):
    gateway = _gateway(network)
    den = network[IP[DEN]]
    changes = {
        "bass": 3,
        "treble": -2,
        "loudness": False,
        "balance": -40,
        "status_light": False,
        "buttons_locked": True,
    }
    gateway.update_room_settings(DEN, changes)
    assert den.sent == [
        ("SetBass", [INSTANCE, ("DesiredBass", 3)]),
        ("SetTreble", [INSTANCE, ("DesiredTreble", -2)]),
        ("SetLoudness", [INSTANCE, ("Channel", "Master"), ("DesiredLoudness", "0")]),
        ("SetVolume", [INSTANCE, ("Channel", "LF"), ("DesiredVolume", 100)]),
        ("SetVolume", [INSTANCE, ("Channel", "RF"), ("DesiredVolume", 60)]),
        ("SetLEDState", [("DesiredLEDState", "Off")]),
        ("SetButtonLockState", [("DesiredButtonLockState", "On")]),
    ]
    assert den.asked == []  # nothing is read first
    assert gateway.room_settings(DEN) == RoomSettings(3, -2, False, -40, False, True, None)
    gateway.update_room_settings(DEN, {"loudness": True, "status_light": True})
    assert den.sent[-2:] == [
        ("SetLoudness", [INSTANCE, ("Channel", "Master"), ("DesiredLoudness", "1")]),
        ("SetLEDState", [("DesiredLEDState", "On")]),
    ]
    gateway.update_room_settings(DEN, {"buttons_locked": False})
    assert den.sent[-1] == ("SetButtonLockState", [("DesiredButtonLockState", "Off")])


def test_only_what_changes_is_sent(network):
    gateway = _gateway(network)
    den = network[IP[DEN]]
    gateway.update_room_settings(DEN, {"treble": 5})
    assert den.sent == [("SetTreble", [INSTANCE, ("DesiredTreble", 5)])]
    den.calls.clear()
    gateway.update_room_settings(DEN, {})
    assert den.calls == []


@pytest.mark.parametrize(
    ("balance", "left", "right"),
    [(0, 100, 100), (-100, 100, 0), (100, 0, 100), (-25, 100, 75), (25, 75, 100)],
)
def test_balance_turns_down_the_other_channel(network, balance, left, right):
    gateway = _gateway(network)
    gateway.update_room_settings(DEN, {"balance": balance})
    assert network[IP[DEN]].sent == [
        ("SetVolume", [INSTANCE, ("Channel", "LF"), ("DesiredVolume", left)]),
        ("SetVolume", [INSTANCE, ("Channel", "RF"), ("DesiredVolume", right)]),
    ]


def test_a_stereo_pair_gets_eq_loudness_and_light_on_both_speakers(network):
    gateway = _gateway(network, [HOME[2], HOME[4]], PAIRED)
    gateway.snapshot()
    left, right = network[IP[KITCHEN]], network[IP[KITCHEN_R]]
    changes = {
        "bass": 2,
        "treble": 1,
        "loudness": True,
        "balance": 10,
        "status_light": False,
        "buttons_locked": True,
    }
    gateway.update_room_settings(KITCHEN, changes)
    shared = ["SetBass", "SetTreble", "SetLoudness", "SetLEDState"]
    assert [action for action, _ in left.sent] == [
        *shared[:3],
        "SetVolume",
        "SetVolume",
        *shared[3:],
        "SetButtonLockState",
    ]
    # Balance is the pair's, and the touch controls lock both: sent to the room's own speaker.
    assert [action for action, _ in right.sent] == shared
    assert gateway.room_settings(KITCHEN).bass == 2
    assert right.asked == []  # read from the room's own speaker only


def test_a_speaker_folded_in_by_its_name_keeps_its_own_settings(network):
    # Without a channel map (a satellite), a speaker is the room's by its name only.
    gateway = _gateway(network)
    gateway.snapshot()
    gateway.update_room_settings(KITCHEN, {"bass": 4, "status_light": False})
    assert network[IP[KITCHEN_R]].calls == []


def test_a_stereo_partner_that_does_not_answer_names_the_room(network):
    gateway = _gateway(network, [HOME[2], HOME[4]], PAIRED)
    gateway.snapshot()
    network[IP[KITCHEN_R]].online = False
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.update_room_settings(KITCHEN, {"bass": 4})
    assert e.value.room_name == "Kitchen"


def test_line_in_settings_are_written_with_explicit_args_and_read_back(network, autoplay):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.line_in = True
    patio.settings["CurrentIcon"] = "Turntable"
    line_in = {
        "name": "Record Player",
        "level": 7,
        "autoplay_room_uuid": LIVING,
        "autoplay_volume": 30,
        "autoplay_include_linked": True,
    }
    gateway.update_room_settings(PATIO, {"line_in": line_in})
    assert patio.sent == [
        (
            "SetAudioInputAttributes",
            [("DesiredName", "Record Player"), ("DesiredIcon", "Turntable")],
        ),
        ("SetLineInLevel", [("DesiredLeftLineInLevel", 7), ("DesiredRightLineInLevel", 7)]),
        ("SetAutoplayRoomUUID", [("RoomUUID", LIVING), SOURCE]),
        ("SetAutoplayVolume", [("Volume", 30), SOURCE]),  # the volume, then that it is used
        ("SetUseAutoplayVolume", [("UseVolume", "1"), SOURCE]),
        ("SetAutoplayLinkedZones", [("IncludeLinkedZones", "1"), SOURCE]),
    ]
    assert patio.asked == [("GetAudioInputAttributes", [])]  # for the icon it keeps
    assert gateway.room_settings(PATIO).line_in == LineIn("Record Player", 7, LIVING, 30, True, 30)


def test_line_in_autoplay_off_and_volume_left_alone(network, autoplay):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.line_in = True
    patio.settings |= {"RoomUUID": LIVING, "UseVolume": "1", "IncludeLinkedZones": "1"}
    changes = {
        "autoplay_room_uuid": None,
        "autoplay_volume": None,
        "autoplay_include_linked": False,
    }
    gateway.update_room_settings(PATIO, {"line_in": changes})
    assert patio.sent == [
        ("SetAutoplayRoomUUID", [("RoomUUID", ""), SOURCE]),
        ("SetUseAutoplayVolume", [("UseVolume", "0"), SOURCE]),
        ("SetAutoplayLinkedZones", [("IncludeLinkedZones", "0"), SOURCE]),
    ]
    assert gateway.room_settings(PATIO).line_in == LineIn(
        "Audio Component", 4, None, None, False, 50
    )  # the volume it keeps for autoplay is kept


def test_line_in_settings_for_a_speaker_without_one_are_not_supported(network):
    gateway = _gateway(network)
    den = network[IP[DEN]]
    for line_in in ({"level": 5}, {}):
        with pytest.raises(NotSupported):
            gateway.update_room_settings(DEN, {"bass": 1, "line_in": line_in})
    assert den.sent == []  # not even the bass
    assert not LINE_IN_ACTIONS & set(den.calls)


@pytest.mark.parametrize(
    "changes",
    [
        {"bass": 11},
        {"treble": -11},
        {"balance": 101},
        {"bass": True},
        {"bass": "3"},
        {"loudness": 1},
        {"status_light": None},
        {"volume": 10},
        {"line_in": {"level": 0}},
        {"line_in": {"level": 11}},
        {"line_in": {"name": ""}},
        {"line_in": {"autoplay_volume": 101}},
        {"line_in": {"autoplay_room_uuid": ""}},
        {"line_in": {"autoplay_include_linked": "yes"}},
        {"line_in": {"icon": "x"}},
        {"line_in": None},
    ],
    ids=repr,
)
def test_settings_out_of_range_are_a_value_error_and_send_nothing(network, changes):
    gateway = _gateway(network)
    network[IP[PATIO]].line_in = True
    with pytest.raises(ValueError):
        gateway.update_room_settings(PATIO, changes)
    assert network[IP[PATIO]].calls == []


@pytest.mark.parametrize("action", ["SetBass", "GetBass"])
def test_a_setting_the_speaker_refuses_is_not_supported(network, action):
    gateway = _gateway(network)
    network[IP[DEN]].refuse[action] = SoCoUPnPException("UPnP Error 402", "402", "<x/>")
    with pytest.raises(NotSupported):
        if action == "SetBass":
            gateway.update_room_settings(DEN, {"bass": 1})
        else:
            gateway.room_settings(DEN)


# -- favorites, the queue, playing a URI (soco_library does the SoCo side) ---------------------

LIBRARY = (
    "favorites",
    "play_favorite",
    "play_uri",
    "queue",
    "play_from_queue",
    "remove_from_queue",
    "move_in_queue",
    "clear_queue",
    "play_spotify",
)
SONG = "spotify:track:EXAMPLETRACK"


def _library(monkeypatch, network) -> list[tuple]:
    """Stand soco_library in with recorders of (function, speaker IP, *arguments).

    Each first reads its speaker's uid, so an unplugged speaker fails as the real read would.
    """
    calls = []

    def recorder(name):
        def record(zone, *args):
            _ = zone.uid
            calls.append((name, next(ip for ip, z in network.items() if z is zone), *args))
            return []

        return record

    for name in LIBRARY:
        monkeypatch.setattr(soco_library, name, recorder(name))
    return calls


@pytest.mark.parametrize(
    ("call", "sent"),
    [
        (lambda g: g.play_favorite(DEN, "FV:2/1"), ("play_favorite", LIVING, "FV:2/1")),
        (
            lambda g: g.play_uri(KITCHEN, "http://example.com/stream", "Example FM", True),
            ("play_uri", "http://example.com/stream", "Example FM", True),
        ),
        (lambda g: g.queue(DEN), ("queue",)),
        (lambda g: g.play_from_queue(DEN, 2), ("play_from_queue", LIVING, 2)),
        (lambda g: g.remove_from_queue(KITCHEN, 2), ("remove_from_queue", 2)),
        (lambda g: g.move_in_queue(DEN, 2, 0), ("move_in_queue", 2, 0)),
        (lambda g: g.clear_queue(LIVING), ("clear_queue",)),
        (
            lambda g: g.play_spotify(KITCHEN, [SONG], "next"),
            ("play_spotify", LIVING, [SONG], "next"),
        ),
    ],
)
def test_group_music_goes_to_the_groups_coordinator(network, monkeypatch, call, sent):
    gateway = _gateway(network)
    gateway.snapshot()
    calls = _library(monkeypatch, network)
    call(gateway)
    name, *args = sent
    assert calls == [(name, IP[LIVING], *args)]


def test_group_music_follows_the_latest_topology(network, monkeypatch):
    gateway = _gateway(network)
    calls = _library(monkeypatch, network)
    gateway.queue(DEN)  # before any snapshot the group is unknown: Den itself is asked
    gateway.snapshot()
    gateway.queue(DEN)
    gateway.queue(PATIO)
    assert calls == [("queue", IP[DEN]), ("queue", IP[LIVING]), ("queue", IP[PATIO])]


def test_group_music_for_an_unknown_room_contacts_nobody(network, monkeypatch):
    gateway = _gateway(network)
    gateway.snapshot()
    calls = _library(monkeypatch, network)
    with pytest.raises(UnknownRoom):
        gateway.clear_queue("RINCON_NOPE")
    assert calls == []


def test_play_spotify_tells_how_many_uris_went_in(network, monkeypatch):
    gateway = _gateway(network)
    gateway.snapshot()
    monkeypatch.setattr(soco_library, "play_spotify", lambda zone, coord, uris, mode: 1)
    assert gateway.play_spotify(DEN, [SONG, SONG], "end") == 1


def test_a_spotify_add_still_going_on_names_the_room_and_leaves_the_speaker_up(
    network, monkeypatch
):
    # The coordinator took the add (a long playlist) and is still at it: it is not offline, and
    # the next reading asks it as ever.
    gateway = _gateway(network, clock=Clock())
    gateway.snapshot()

    def still_adding(zone, coord, uris, mode):
        _ = zone.uid  # the request went out to the coordinator
        raise soco_library.QueueStillChanging("still adding") from ReadTimeout("read timed out")

    monkeypatch.setattr(soco_library, "play_spotify", still_adding)
    with pytest.raises(StillAdding) as e:
        gateway.play_spotify(DEN, [SONG], "replace")
    assert e.value.room_name == "Living Room"  # Den's group's coordinator
    living = network[IP[LIVING]]
    living.calls.clear()
    assert gateway.snapshot().rooms[LIVING].online
    assert living.calls  # asked again, not left alone as a down speaker


def test_a_read_timeout_outside_a_spotify_add_is_unreachable_as_ever(network, monkeypatch):
    gateway = _gateway(network, clock=Clock())
    gateway.snapshot()

    def remove(zone, index):
        raise ReadTimeout("read timed out")

    monkeypatch.setattr(soco_library, "remove_from_queue", remove)
    with pytest.raises(SpeakerUnreachable):
        gateway.remove_from_queue(DEN, 0)


@pytest.mark.parametrize("uris", [["spotify:episode:EXAMPLEEPISODE"], []])
def test_spotify_that_sharelink_cant_add_contacts_nobody(network, monkeypatch, uris):
    # Not even the coordinator: a refusal would count as its answer, and end a down window.
    gateway = _gateway(network)
    gateway.snapshot()
    calls = _library(monkeypatch, network)
    for zone in network.values():
        zone.calls.clear()
    with pytest.raises(NotSupported):
        gateway.play_spotify(DEN, uris, "replace")
    assert calls == [] and all(zone.calls == [] for zone in network.values())


def test_group_music_with_the_coordinator_unplugged_names_it(network, monkeypatch):
    gateway = _gateway(network, offline={LIVING})
    gateway.snapshot()
    _library(monkeypatch, network)
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.queue(DEN)
    assert e.value.room_name == "Living Room"


@pytest.mark.parametrize(
    ("failure", "raised"),
    [
        (
            SoCoUPnPException("UPnP Error 714 received: Illegal MIME-type", "714", "<x/>"),
            NotSupported,
        ),
        (SoCoException("unparseable reply"), SpeakerError),
        (ConnectTimeout("RemoveTrackFromQueue: timed out"), SpeakerUnreachable),
        (UnknownItem(5), UnknownItem),
    ],
    ids=["refused", "unreadable", "unreachable", "no-such-entry"],
)
def test_group_music_failures_are_gateway_errors(network, monkeypatch, failure, raised):
    gateway = _gateway(network)
    gateway.snapshot()

    def remove(zone, index):
        raise failure

    monkeypatch.setattr(soco_library, "remove_from_queue", remove)
    with pytest.raises(raised):
        gateway.remove_from_queue(DEN, 5)


def test_favorites_are_read_from_the_first_online_room(network, monkeypatch):
    gateway = _gateway(network, offline={LIVING})
    gateway.snapshot()
    calls = _library(monkeypatch, network)
    assert gateway.favorites() == []
    assert calls == [("favorites", IP[DEN])]


def test_favorites_come_from_the_next_room_if_one_fails(network, monkeypatch):
    gateway = _gateway(network)
    gateway.snapshot()
    network[IP[LIVING]].online = False  # unplugged since the snapshot
    calls = _library(monkeypatch, network)
    gateway.favorites()
    assert calls == [("favorites", IP[DEN])]
    assert "uid" in network[IP[LIVING]].calls


def test_favorites_with_every_room_offline_try_one_and_name_it(network, monkeypatch):
    gateway = _gateway(network, offline={LIVING, DEN, KITCHEN, PATIO, KITCHEN_R})
    gateway.snapshot()
    _library(monkeypatch, network)
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.favorites()
    assert e.value.room_name == "Living Room"
    assert ["uid" in network[IP[u]].calls for u in (LIVING, DEN, KITCHEN, PATIO)] == [
        True,
        False,
        False,
        False,
    ]


def test_favorites_of_a_house_without_speakers_are_none(network):
    assert SocoGateway(1401, list).favorites() == []


# -- alarms (soco_alarms does the SoCo side): the household's list is on every speaker ----------

ALARM = Alarm(None, DEN, "07:00", WEEK, True, 20, False, AlarmSource("chime"), "01:00")


def _alarms(
    monkeypatch, network, listed: list[Alarm] | None = None, unreadable: list[str] | None = None
) -> list[tuple]:
    """Stand soco_alarms in with recorders of (function, speaker IP, *arguments); alarms() gives
    `listed`, and the ids `unreadable`, save_alarm 7. Each first reads its speaker's uid, so an
    unplugged one fails."""
    calls = []

    def recorder(name, result):
        def record(zone, *args):
            _ = zone.uid
            calls.append((name, next(ip for ip, z in network.items() if z is zone), *args))
            return result

        return record

    monkeypatch.setattr(soco_alarms, "alarms", recorder("alarms", (listed or [], unreadable or [])))
    monkeypatch.setattr(soco_alarms, "save_alarm", recorder("save_alarm", 7))
    monkeypatch.setattr(soco_alarms, "delete_alarm", recorder("delete_alarm", None))
    monkeypatch.setattr(soco_alarms, "set_alarm_enabled", recorder("set_alarm_enabled", None))
    return calls


def test_alarms_are_read_from_the_first_online_room(network, monkeypatch):
    gateway = _gateway(network, offline={LIVING})
    gateway.snapshot()
    calls = _alarms(monkeypatch, network, [ALARM])
    assert gateway.alarms() == AlarmList((ALARM,), 0)
    assert calls == [("alarms", IP[DEN])]


def test_alarms_the_hub_cannot_read_are_counted_and_logged_by_id_only_now_and_then(
    network, monkeypatch, caplog
):
    clock = Clock()
    gateway = _gateway(network, clock=clock)
    gateway.snapshot()
    _alarms(monkeypatch, network, [ALARM], ["4", "x<9>"])  # an id of any other shape: "?"
    caplog.clear()
    assert gateway.alarms() == AlarmList((ALARM,), 2)
    logged = [(r.getMessage(), r.exc_info) for r in caplog.records if r.levelname == "WARNING"]
    assert logged == [
        ("alarm 4 is set in a way the hub can't read: it is not shown", None),
        ("alarm ? is set in a way the hub can't read: it is not shown", None),
    ]
    caplog.clear()
    gateway.alarms()
    clock.now += 599
    gateway.alarms()
    assert _warnings(caplog) == []
    clock.now += 1
    gateway.alarms()
    assert len(_warnings(caplog)) == 2


def test_alarms_come_from_the_next_room_if_one_fails(network, monkeypatch):
    gateway = _gateway(network)
    gateway.snapshot()
    network[IP[LIVING]].online = False  # unplugged since the snapshot
    calls = _alarms(monkeypatch, network)
    assert gateway.alarms() == AlarmList(())
    assert calls == [("alarms", IP[DEN])]


def test_alarms_with_every_room_offline_try_one_and_name_it(network, monkeypatch):
    gateway = _gateway(network, offline={LIVING, DEN, KITCHEN, PATIO, KITCHEN_R})
    gateway.snapshot()
    _alarms(monkeypatch, network)
    with pytest.raises(SpeakerUnreachable) as e:
        gateway.alarms()
    assert e.value.room_name == "Living Room"


def test_alarms_of_a_house_without_speakers_are_none(network):
    assert SocoGateway(1401, list).alarms() == AlarmList(())


def test_an_alarm_is_saved_through_the_first_online_room_with_the_rooms_the_hub_knows(
    network, monkeypatch
):
    gateway = _gateway(network, offline={LIVING})
    gateway.snapshot()
    calls = _alarms(monkeypatch, network)
    assert gateway.save_alarm(ALARM) == 7
    gateway.delete_alarm(4)
    gateway.set_alarm_enabled(4, False)
    rooms = [LIVING, DEN, KITCHEN, PATIO]  # the rooms of the latest snapshot, offline ones too
    assert calls == [
        ("save_alarm", IP[DEN], ALARM, rooms),
        ("delete_alarm", IP[DEN], 4),
        ("set_alarm_enabled", IP[DEN], 4, False),
    ]


def test_a_save_before_the_first_reading_reads_the_house_for_its_rooms(network, monkeypatch):
    gateway = _gateway(network)
    calls = _alarms(monkeypatch, network)
    gateway.save_alarm(ALARM)
    assert calls == [("save_alarm", IP[LIVING], ALARM, [LIVING, DEN, KITCHEN, PATIO])]


@pytest.mark.parametrize(
    "call",
    [
        lambda g: g.save_alarm(ALARM),
        lambda g: g.delete_alarm(4),
        lambda g: g.set_alarm_enabled(4, True),
    ],
    ids=["save", "delete", "switch"],
)
def test_a_change_to_the_alarms_goes_to_one_room_only(network, monkeypatch, call):
    # Not another room after a timeout: the first may have saved it all the same.
    gateway = _gateway(network)
    gateway.snapshot()
    network[IP[LIVING]].online = False
    calls = _alarms(monkeypatch, network)
    with pytest.raises(SpeakerUnreachable) as e:
        call(gateway)
    assert e.value.room_name == "Living Room"
    assert calls == []
    assert all("uid" not in network[IP[u]].calls for u in (DEN, KITCHEN, PATIO))


def test_an_alarm_out_of_shape_is_a_value_error_and_contacts_nobody(network, monkeypatch):
    gateway = _gateway(network)
    gateway.snapshot()
    calls = _alarms(monkeypatch, network)
    for zone in network.values():
        zone.calls.clear()
    with pytest.raises(ValueError):
        gateway.save_alarm(replace(ALARM, start="7:00"))
    assert calls == [] and all(zone.calls == [] for zone in network.values())


def test_changes_to_the_alarms_of_a_house_without_speakers(network):
    gateway = SocoGateway(1401, list)
    with pytest.raises(InvalidAlarm) as e:
        gateway.save_alarm(ALARM)
    assert e.value.field == "room_uuid"
    with pytest.raises(UnknownItem):
        gateway.delete_alarm(4)
    with pytest.raises(UnknownItem):
        gateway.set_alarm_enabled(4, True)


@pytest.mark.parametrize(
    ("failure", "raised"),
    [
        (SoCoUPnPException("UPnP Error 801 received", "801", "<x/>"), NotSupported),
        (SoCoException("unreadable alarm list"), SpeakerError),
        (ET.ParseError("not XML"), SpeakerError),
        (ConnectTimeout("CreateAlarm: timed out"), SpeakerUnreachable),
        (UnknownItem(4), UnknownItem),
        (InvalidAlarm("source", "unknown_favorite", "no such favorite"), InvalidAlarm),
    ],
    ids=["refused", "unreadable", "not-xml", "unreachable", "no-such-alarm", "invalid"],
)
def test_alarm_failures_are_gateway_errors(network, monkeypatch, failure, raised):
    gateway = _gateway(network)
    gateway.snapshot()

    def fail(zone, *args):
        raise failure

    for name in ("alarms", "save_alarm", "delete_alarm", "set_alarm_enabled"):
        monkeypatch.setattr(soco_alarms, name, fail)
    for call in (
        gateway.alarms,
        lambda: gateway.save_alarm(ALARM),
        lambda: gateway.delete_alarm(4),
        lambda: gateway.set_alarm_enabled(4, True),
    ):
        with pytest.raises(raised):
            call()


# -- events ------------------------------------------------------------------------------------

ROOMS = (LIVING, DEN, KITCHEN, PATIO)


def _services(zone: FakeZone) -> list[str]:
    return [s.service for s in zone.subscriptions]


def _all_subscriptions(network) -> list[FakeSubscription]:
    return [s for zone in network.values() for s in zone.subscriptions]


def _warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]


def _subscribed(network, on_change=lambda: None, **kwargs) -> SocoGateway:
    """A gateway subscribed to events, after the first snapshot made the subscriptions."""
    gateway = _gateway(network, **kwargs)
    gateway.subscribe(on_change)
    gateway.snapshot()
    return gateway


def test_subscribe_sets_the_listener_port_and_leaves_subscribing_to_the_snapshot(network):
    _gateway(network).subscribe(lambda: None)
    assert soco.config.EVENT_LISTENER_PORT == 1401
    # SoCo's listener read the configured port when soco.events was imported.
    assert soco.events.event_listener.requested_port_number == 1401
    assert _all_subscriptions(network) == []


def test_snapshot_before_subscribe_subscribes_nothing(network):
    _gateway(network).snapshot()  # main loads and the hub reads before it subscribes
    assert _all_subscriptions(network) == []


def test_each_online_room_is_subscribed_to_three_services(network):
    _subscribed(network)
    for uuid in ROOMS:
        assert _services(network[IP[uuid]]) == list(SERVICES)
    assert all(s.auto_renew for s in _all_subscriptions(network))
    assert network[IP[KITCHEN_R]].calls == []  # a stereo partner: its room is subscribed


def test_subscriptions_ask_for_ten_minutes_so_a_lost_one_heals_soon(network):
    """A speaker that reboots forgets its subscriptions: renewing every few minutes finds out."""
    _subscribed(network)
    assert {s.requested_timeout for s in _all_subscriptions(network)} == {600}


def test_the_event_listener_address_is_logged_once_it_listens(network, caplog):
    caplog.set_level(logging.INFO, logger="sonos_hub.soco_events")
    gateway = _subscribed(network)
    gateway.snapshot()
    logged = [r.getMessage() for r in caplog.records if "event listener" in r.getMessage()]
    assert logged == ["UPnP event listener on 192.168.1.10:1401"]


def test_an_event_listener_on_another_port_is_a_warning(network, caplog):
    soco.events.event_listener.taken = {1401}  # something else on the host has it
    _subscribed(network)
    [warning] = _warnings(caplog)
    assert "1402" in warning and "1401" in warning


def test_a_subscription_that_keeps_failing_is_logged_rarely(network, caplog):
    clock = Clock()
    gateway = _gateway(network, clock=clock)
    network[IP[PATIO]].refuse["subscribe"] = ConnectTimeout("SUBSCRIBE: timed out")
    gateway.subscribe(lambda: None)
    for _ in range(3):
        gateway.snapshot()  # each one tries again
    assert len(_warnings(caplog)) == 1
    caplog.clear()
    clock.now += 600
    gateway.snapshot()
    [again] = [r for r in caplog.records if r.levelname == "WARNING"]
    assert "Patio" in again.getMessage() and again.exc_info is None


def test_every_event_reports_a_change(network):
    changes = []
    _subscribed(network, lambda: changes.append(1))
    subscriptions = _all_subscriptions(network)
    for s in subscriptions:
        s.event()
    assert len(changes) == len(subscriptions) == 12


def test_live_subscriptions_are_kept(network):
    gateway = _subscribed(network)
    gateway.snapshot()
    subscriptions = _all_subscriptions(network)
    assert len(subscriptions) == 12 and not any(s.unsubscribed for s in subscriptions)


def test_lost_subscription_is_renewed_at_the_next_snapshot(network):
    gateway = _subscribed(network)
    patio = network[IP[PATIO]]
    old = list(patio.subscriptions)
    old[1].is_subscribed = False  # SoCo cancelled it: its renewal failed
    gateway.snapshot()
    assert all(s.unsubscribed for s in old)
    assert _services(patio) == list(SERVICES) * 2
    assert len(_all_subscriptions(network)) == 15  # the other rooms are left alone


def test_room_offline_at_start_is_subscribed_once_it_answers(network):
    clock = Clock()
    gateway = _subscribed(network, offline={DEN}, clock=clock)
    den = network[IP[DEN]]
    assert den.subscriptions == [] and not any(c.startswith("subscribe") for c in den.calls)
    den.online = True
    clock.now += DOWN_S
    gateway.snapshot(probe_down=True)
    assert _services(den) == list(SERVICES)


def test_room_back_online_is_resubscribed_even_if_its_subscriptions_look_live(network):
    clock = Clock()
    gateway = _subscribed(network, clock=clock)
    den = network[IP[DEN]]
    old = list(den.subscriptions)
    den.online = False  # power-cycled: a rebooted speaker forgets its subscriptions
    gateway.snapshot()
    den.online = True
    clock.now += DOWN_S
    gateway.snapshot(probe_down=True)
    assert all(s.unsubscribed for s in old)
    assert _services(den) == list(SERVICES) * 2


def test_failed_subscription_is_logged_and_retried_at_the_next_snapshot(network, caplog):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.refuse["subscribe"] = ConnectTimeout("SUBSCRIBE: timed out")
    gateway.subscribe(lambda: None)
    gateway.snapshot()
    [warning] = _warnings(caplog)
    assert warning.startswith("no events from Patio yet")
    assert [c for c in patio.calls if c.startswith("subscribe")] == ["subscribe avTransport"]
    del patio.refuse["subscribe"]
    gateway.snapshot()
    assert _services(patio) == list(SERVICES)


@pytest.mark.parametrize(
    "error",
    [
        KeyError("sid"),  # a SUBSCRIBE reply without the headers SoCo expects
        RuntimeError("can't start new thread"),  # SoCo's auto-renew thread
        UnboundLocalError("server"),  # SoCo's listener found every port in use
    ],
    ids=["missing-header", "no-thread", "no-port"],
)
def test_any_subscription_error_is_logged_and_retried_without_failing_the_snapshot(
    network, caplog, error
):
    gateway = _gateway(network)
    patio = network[IP[PATIO]]
    patio.refuse["subscribe"] = error
    gateway.subscribe(lambda: None)
    state = gateway.snapshot()
    assert len(state.rooms) == 4 and state.rooms[PATIO].online
    [warning] = _warnings(caplog)
    assert warning.startswith("no events from Patio yet")
    assert all(_services(network[IP[uuid]]) == list(SERVICES) for uuid in (LIVING, DEN, KITCHEN))
    del patio.refuse["subscribe"]
    gateway.snapshot()
    assert _services(patio) == list(SERVICES)


def test_subscription_trouble_never_fails_a_snapshot(network, caplog, monkeypatch):
    def broken_sync(self, state):
        raise RuntimeError("subscriptions in a bad state")

    monkeypatch.setattr(soco_events.EventSubscriptions, "sync", broken_sync)
    gateway = _gateway(network)
    gateway.subscribe(lambda: None)
    assert len(gateway.snapshot().rooms) == 4
    assert "subscriptions in a bad state" in caplog.text
    gateway.set_volume(PATIO, 30)  # and commands still go where the snapshot says
    assert network[IP[PATIO]].sent == [("volume", 30)]


def test_a_listener_that_cannot_start_is_logged_not_raised(network, caplog):
    gateway = _gateway(network)
    for uuid in ROOMS:
        # What SoCo raises when its listener found no local address to listen on.
        network[IP[uuid]].refuse["subscribe"] = ValueError("not enough values to unpack")
    gateway.subscribe(lambda: None)
    assert len(gateway.snapshot().rooms) == 4
    assert len(_warnings(caplog)) == 4


def test_renewal_failure_is_logged_and_reported_as_a_change(network, caplog):
    changes = []
    _subscribed(network, lambda: changes.append(1))
    network[IP[PATIO]].subscriptions[0].auto_renew_fail(ConnectTimeout("renew: timed out"))
    [warning] = _warnings(caplog)
    assert "Patio" in warning
    assert changes == [1]  # its refresh resubscribes it


def test_load_drops_every_subscription_for_the_next_snapshot_to_renew(network):
    gateway = _subscribed(network)
    old = _all_subscriptions(network)
    # A Discover finds Patio at .99; the topology already says so.
    moved = (
        f'<ZoneGroupMember UUID="{PATIO}" ZoneName="Patio"'
        ' Location="http://192.168.1.99:1400/xml/device_description.xml"/>'
    )
    topology = _zgs(
        (LIVING, _member(LIVING) + _member(DEN) + _member(KITCHEN) + _member(KITCHEN_R, INVISIBLE)),
        (PATIO, moved),
    )
    for zone in network.values():
        zone.topology = topology
    network["192.168.1.99"] = FakeZone(True, topology, "Sonos Connect:Amp", PATIO)
    gateway.load([(LIVING, IP[LIVING]), (PATIO, "192.168.1.99")])
    assert len(old) == 12 and all(s.unsubscribed for s in old)
    assert len(_all_subscriptions(network)) == 12  # nothing new until the snapshot

    gateway.snapshot()
    new = [s for s in _all_subscriptions(network) if s not in old]
    assert len(new) == 12 and not any(s.unsubscribed for s in new)
    assert _services(network["192.168.1.99"]) == list(SERVICES)


def test_close_unsubscribes_everything_and_stops_the_listener(network):
    gateway = _subscribed(network)
    gateway.close()
    subscriptions = _all_subscriptions(network)
    assert len(subscriptions) == 12 and all(s.unsubscribed for s in subscriptions)
    assert soco.events.event_listener.stopped
    gateway.snapshot()
    assert len(_all_subscriptions(network)) == 12  # closed: nothing is subscribed again


async def _started(hub: StateHub) -> None:
    """Start the hub and wait for its first reading, which it makes in the background."""
    await hub.start()
    deadline = time.monotonic() + 2
    while not hub.ready:
        assert time.monotonic() < deadline, "no first reading"
        await asyncio.sleep(0.01)


@pytest.mark.anyio
async def test_only_the_hub_reconcile_probes_a_down_speaker(network):
    clock = Clock()
    gateway = _gateway(network, offline={DEN}, clock=clock)
    hub = StateHub(gateway, asyncio.get_running_loop(), reconcile_s=0.2)
    await _started(hub)
    try:
        den = network[IP[DEN]]
        den.online, den.calls = True, []  # plugged back in
        clock.now += DOWN_S
        await hub.refresh()  # as after a command
        assert den.calls == [] and not hub.state.rooms[DEN].online
        deadline = time.monotonic() + 2
        while not hub.state.rooms[DEN].online:
            assert time.monotonic() < deadline, "not probed by the reconcile"
            await asyncio.sleep(0.01)
    finally:
        await hub.stop()


@pytest.mark.anyio
async def test_the_hub_reconcile_renews_a_lost_subscription(network):
    gateway = _gateway(network)
    hub = StateHub(gateway, asyncio.get_running_loop(), reconcile_s=0.05)
    await _started(hub)
    try:
        patio = network[IP[PATIO]]
        assert _services(patio) == list(SERVICES)  # made by the hub's first refresh
        patio.subscriptions[0].is_subscribed = False
        deadline = time.monotonic() + 2
        while len(patio.subscriptions) < 6:
            assert time.monotonic() < deadline, "not resubscribed"
            await asyncio.sleep(0.01)
    finally:
        await hub.stop()
