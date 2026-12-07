"""soco_alarms against a stand-in speaker whose AlarmClock lists, creates, updates and destroys
alarms as XML, the way an S1 speaker does: every alarm saved reads back as it was saved."""

import xml.etree.ElementTree as ET
from dataclasses import replace
from xml.sax.saxutils import escape

import pytest
from soco.exceptions import SoCoException, SoCoUPnPException
from test_soco_library import (
    ALBUM_URI,
    BARE_URI,
    PLAYLIST_URI,
    RADIO_URI,
    Coordinator,
    _reference,
)

from sonos_hub import soco_alarms
from sonos_hub.gateway import InvalidAlarm, UnknownItem
from sonos_hub.model import WEEK, Alarm, AlarmSource

LIVING, DEN = "RINCON_000E58A1B2C301400", "RINCON_000E58A1B2C401400"
ROOMS = [LIVING, DEN]
CHIME = "x-rincon-buzzer:0"
# CreateAlarm's arguments, in the order the speakers' AlarmClock description lists them; ListAlarms
# reports StartLocalTime as StartTime.
CREATE = [
    "StartLocalTime",
    "Duration",
    "Recurrence",
    "Enabled",
    "RoomUUID",
    "ProgramURI",
    "ProgramMetaData",
    "PlayMode",
    "Volume",
    "IncludeLinkedZones",
]
TITLED = (  # the metadata play_uri sends with a stream: shown as a station of that name
    '<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
    'xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" '
    'xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
    '<item id="R:0/0/0" parentID="R:0/0" restricted="true">'
    "<dc:title>{}</dc:title><upnp:class>"
    "object.item.audioItem.audioBroadcast</upnp:class><desc "
    'id="cdudn" nameSpace="urn:schemas-rinconnetworks-com:'
    'metadata-1-0/">SA_RINCON65031_</desc></item></DIDL-Lite>'
)


def listed(alarm_id: str, **values: str) -> dict[str, str]:
    """One <Alarm> of a ListAlarms reply, as its attributes: a daily chime by default."""
    return {
        "ID": alarm_id,
        "StartTime": "07:00:00",
        "Duration": "01:00:00",
        "Recurrence": "DAILY",
        "Enabled": "1",
        "RoomUUID": LIVING,
        "ProgramURI": CHIME,
        "ProgramMetaData": "",
        "PlayMode": "NORMAL",
        "Volume": "20",
        "IncludeLinkedZones": "0",
        **values,
    }


class AlarmClock:
    """Stands in for a speaker's AlarmClock: the household's alarms, each kept as the attributes
    ListAlarms reports. Every action must get its explicit argument list, in the order of the
    service description; each is recorded in `sent`. A name in `refuse` raises that exception, as
    a UPnP fault does; `reply` replaces ListAlarms' reply."""

    def __init__(self, *alarms: dict[str, str]) -> None:
        self.alarms = {a.get("ID", ""): dict(a) for a in alarms}
        self.next_id = 1 + max((int(i) for i in self.alarms if i.isdigit()), default=0)
        self.sent: list[tuple[str, list]] = []
        self.refuse: dict[str, Exception] = {}
        self.reply: object = None

    def _record(self, action: str, args: list, names: list[str]) -> dict:
        assert isinstance(args, list) and [name for name, _ in args] == names, (action, args)
        self.sent.append((action, args))
        if action in self.refuse:
            raise self.refuse[action]
        return dict(args)

    def ListAlarms(self, args: list) -> object:
        self._record("ListAlarms", args, [])
        if self.reply is not None:
            return self.reply
        root = ET.Element("Alarms")
        for attributes in self.alarms.values():
            ET.SubElement(root, "Alarm", attributes)
        return {
            "CurrentAlarmList": ET.tostring(root, encoding="unicode"),
            "CurrentAlarmListVersion": f"{LIVING}:{len(self.sent)}",
        }

    def CreateAlarm(self, args: list) -> dict:
        values = self._record("CreateAlarm", args, CREATE)
        alarm_id = str(self.next_id)
        self.next_id += 1
        self.alarms[alarm_id] = self._listed(alarm_id, values)
        return {"AssignedID": alarm_id}

    def UpdateAlarm(self, args: list) -> bool:
        values = self._record("UpdateAlarm", args, ["ID", *CREATE])
        alarm_id = str(values.pop("ID"))
        if alarm_id not in self.alarms:
            raise SoCoUPnPException("UPnP Error 801 received", "801", "<x/>")
        self.alarms[alarm_id] = self._listed(alarm_id, values)
        return True

    def DestroyAlarm(self, args: list) -> bool:
        values = self._record("DestroyAlarm", args, ["ID"])
        del self.alarms[str(values["ID"])]
        return True

    @staticmethod
    def _listed(alarm_id: str, values: dict) -> dict[str, str]:
        start = values.pop("StartLocalTime")
        return {"ID": alarm_id, "StartTime": start, **{k: str(v) for k, v in values.items()}}


class Speaker(Coordinator):
    """Any speaker of the household: its AlarmClock, and the Sonos Favorites (FV:2) it serves."""

    def __init__(self, *alarms: dict[str, str]) -> None:
        super().__init__()
        self.alarmClock = AlarmClock(*alarms)


def alarm(**values) -> Alarm:
    """A new alarm: 07:00 every day in the Living Room, the chime at 20 for an hour."""
    fields = {
        "id": None,
        "room_uuid": LIVING,
        "start": "07:00",
        "days": WEEK,
        "enabled": True,
        "volume": 20,
        "include_linked": False,
        "source": AlarmSource("chime"),
        "duration": "01:00",
    } | values
    return Alarm(**fields)


def readable(speaker: Speaker) -> list[Alarm]:
    """The speaker's alarms as the hub reads them, none of them unreadable."""
    alarms, unreadable = soco_alarms.alarms(speaker)
    assert unreadable == []
    return alarms


def sent(speaker: Speaker) -> list[str]:
    """The AlarmClock actions sent, by name."""
    return [action for action, _ in speaker.alarmClock.sent]


# -- days and the speakers' Recurrence ---------------------------------------------------------


@pytest.mark.parametrize(
    ("recurrence", "days"),
    [
        ("DAILY", WEEK),
        ("WEEKDAYS", ("MO", "TU", "WE", "TH", "FR")),
        ("WEEKENDS", ("SA", "SU")),
        ("ONCE", ()),
        ("ON_135", ("MO", "WE", "FR")),
        ("ON_06", ("SA", "SU")),
        ("ON_60", ("SA", "SU")),  # in any order
        ("ON_666", ("SA",)),
        ("ON_0123456", WEEK),
        ("ON_", ()),
    ],
)
def test_a_recurrence_reads_as_the_days_of_the_week_it_goes_off(recurrence, days):
    assert soco_alarms.days_of(recurrence) == days


@pytest.mark.parametrize(
    ("days", "recurrence"),
    [
        (WEEK, "DAILY"),
        (("MO", "TU", "WE", "TH", "FR"), "WEEKDAYS"),
        (("SA", "SU"), "WEEKENDS"),
        ((), "ONCE"),
        (("MO", "WE", "FR"), "ON_135"),
        (("MO", "SU"), "ON_01"),  # Sonos counts from Sunday, 0
        (("TU", "WE", "TH", "FR", "SA"), "ON_23456"),
    ],
)
def test_days_are_sent_as_the_speakers_recurrence_its_keywords_where_one_fits(days, recurrence):
    assert soco_alarms.recurrence(days) == recurrence


@pytest.mark.parametrize("recurrence", ["", "SOMETIMES", "ON_7", "ON_1a", "on_1", "DAILY "])
def test_a_recurrence_the_hub_does_not_know_is_unreadable(recurrence):
    with pytest.raises(SoCoException):
        soco_alarms.days_of(recurrence)


# -- reading -----------------------------------------------------------------------------------


def test_alarms_read_each_alarm_and_what_it_plays():
    speaker = Speaker(
        listed("4", StartTime="06:30:00", Duration="", Recurrence="WEEKDAYS"),
        listed(
            "7",
            StartTime="08:15:00",
            Duration="00:30:00",
            Recurrence="ON_06",
            Enabled="0",
            RoomUUID=DEN,
            ProgramURI=PLAYLIST_URI,
            ProgramMetaData=_reference("Morning Jazz", "object.container.playlistContainer"),
            PlayMode="SHUFFLE",
            Volume="35",
            IncludeLinkedZones="1",
        ),
        listed(
            "9", StartTime="21:00:00", ProgramURI=f"x-rincon-queue:{LIVING}#0", Recurrence="ONCE"
        ),
    )
    assert readable(speaker) == [
        Alarm(4, LIVING, "06:30", WEEK[:5], True, 20, False, AlarmSource("chime"), None),
        Alarm(
            7,
            DEN,
            "08:15",
            ("SA", "SU"),
            False,
            35,
            True,
            AlarmSource("favorite", "FV:2/2", title="Morning Jazz"),
            "00:30",
        ),
        Alarm(9, LIVING, "21:00", (), True, 20, False, AlarmSource("queue"), "01:00"),
    ]
    assert sent(speaker) == ["ListAlarms"]


def test_alarms_are_listed_by_time_then_id():
    speaker = Speaker(
        listed("3", StartTime="09:00:00"),
        listed("1", StartTime="09:00:00", RoomUUID=DEN),
        listed("2", StartTime="06:00:00"),
    )
    assert [a.id for a in readable(speaker)] == [2, 1, 3]


@pytest.mark.parametrize(
    ("uri", "meta", "source"),
    [
        # A favorite goes by its URI, before anything else: this one is a bare stream.
        (BARE_URI, "", AlarmSource("favorite", "FV:2/6", title="Bare Stream")),
        (RADIO_URI, "", AlarmSource("favorite", "FV:2/1", title="Example Radio")),
        (
            "x-rincon-mp3radio://example.com/live",
            TITLED.format("Example FM"),
            AlarmSource("stream", uri="http://example.com/live", title="Example FM"),
        ),
        (
            "https://example.com/live",
            TITLED.format("Secure &amp; FM"),
            AlarmSource("stream", uri="https://example.com/live", title="Secure & FM"),
        ),
        ("http://example.com/plain", "", AlarmSource("stream", uri="http://example.com/plain")),
        # What the hub has no name for: kept, with whatever title its metadata gives.
        (
            "x-sonosapi-hls:EXAMPLE?sid=204",
            _reference("A Podcast", "object.item.audioItem.podcast"),
            AlarmSource("other", title="A Podcast"),
        ),
        ("x-rincon-queue:RINCON_000E58A1B2C601400#0", "", AlarmSource("other")),  # another's
        ("x-sonosapi-stream:s1?sid=254", "not XML", AlarmSource("other")),
        ("", "", AlarmSource("other")),
    ],
)
def test_what_an_alarm_plays(uri, meta, source):
    speaker = Speaker(listed("1", ProgramURI=uri, ProgramMetaData=meta))
    (read,) = readable(speaker)
    assert read.source == source


def test_favorites_are_read_only_when_an_alarm_plays_something_else_than_the_chime_or_queue():
    speaker = Speaker(listed("1"), listed("2", ProgramURI=f"x-rincon-queue:{LIVING}#0"))
    readable(speaker)
    assert speaker.browsed == []
    assert readable(Speaker()) == []


def test_a_volume_out_of_range_is_taken_into_it():
    speaker = Speaker(listed("1", Volume="120"), listed("2", Volume="-4", StartTime="08:00:00"))
    assert [a.volume for a in readable(speaker)] == [100, 0]


@pytest.mark.parametrize(
    "change",
    [
        {"ID": "x"},
        {"ID": "-1"},
        {"ID": "4294967296"},
        {"StartTime": "7:00"},
        {"StartTime": "24:00:00"},
        {"Duration": "01:00"},
        {"Recurrence": "SOMETIMES"},
        {"Enabled": "maybe"},
        {"IncludeLinkedZones": ""},
        {"Volume": "loud"},
        {"RoomUUID": ""},
    ],
)
def test_an_alarm_the_hub_cannot_read_is_left_out_by_its_id_and_the_rest_are_read(change):
    attributes = listed("2", **change)
    speaker = Speaker(listed("1"), attributes, listed("3", StartTime="09:00:00"))
    alarms, unreadable = soco_alarms.alarms(speaker)
    assert [a.id for a in alarms] == [1, 3]
    assert unreadable == [attributes["ID"]]


@pytest.mark.parametrize("missing", ["ID", "StartTime", "PlayMode", "ProgramMetaData", "Volume"])
def test_an_alarm_without_an_attribute_is_left_out(missing):
    attributes = listed("2", StartTime="06:00:00")
    del attributes[missing]
    alarms, unreadable = soco_alarms.alarms(Speaker(listed("1"), attributes))
    assert [a.id for a in alarms] == [1]
    assert unreadable == [attributes.get("ID", "")]


@pytest.mark.parametrize(
    "call",
    [
        lambda speaker: soco_alarms.save_alarm(speaker, alarm(id=2, volume=5), ROOMS),
        lambda speaker: soco_alarms.delete_alarm(speaker, 2),
    ],
    ids=["save", "delete"],
)
def test_an_alarm_the_hub_cannot_read_is_one_it_does_not_change(call):
    # Not shown, so not offered: as if there were none, and nothing is sent.
    speaker = Speaker(listed("1"), listed("2", Recurrence="SOMETIMES"))
    with pytest.raises(UnknownItem):
        call(speaker)
    assert sent(speaker) == ["ListAlarms"]
    assert speaker.browsed == []


@pytest.mark.parametrize(
    "reply",
    [
        True,  # SoCo's reply without values
        {"CurrentAlarmListVersion": "x:1"},
        {"CurrentAlarmList": "<Alarms><Alarm"},
        {"CurrentAlarmList": "<Nothing/>"},
    ],
)
def test_an_alarm_list_that_cannot_be_read_is_unreadable(reply):
    speaker = Speaker()
    speaker.alarmClock.reply = reply
    with pytest.raises((SoCoException, ET.ParseError)):
        readable(speaker)


# -- saving ------------------------------------------------------------------------------------


def test_a_new_alarm_is_created_with_every_argument_and_reads_back_as_it_was_saved():
    speaker = Speaker(listed("4"))
    new = alarm(start="06:45", days=("MO", "WE", "FR"), volume=35, include_linked=True)
    assert soco_alarms.save_alarm(speaker, new, ROOMS) == 5
    assert speaker.alarmClock.sent[-1] == (
        "CreateAlarm",
        [
            ("StartLocalTime", "06:45:00"),
            ("Duration", "01:00:00"),
            ("Recurrence", "ON_135"),
            ("Enabled", "1"),
            ("RoomUUID", LIVING),
            ("ProgramURI", CHIME),
            ("ProgramMetaData", ""),
            ("PlayMode", "NORMAL"),
            ("Volume", 35),
            ("IncludeLinkedZones", "1"),
        ],
    )
    assert next(a for a in readable(speaker) if a.id == 5) == Alarm(
        5,
        LIVING,
        "06:45",
        ("MO", "WE", "FR"),
        True,
        35,
        True,
        AlarmSource("chime"),
        "01:00",
    )


def test_an_alarm_that_plays_until_stopped_is_sent_without_a_duration():
    speaker = Speaker()
    soco_alarms.save_alarm(speaker, alarm(duration=None, enabled=False), ROOMS)
    args = dict(speaker.alarmClock.sent[-1][1])
    assert (args["Duration"], args["Enabled"]) == ("", "0")
    assert readable(speaker)[0].duration is None


@pytest.mark.parametrize(
    ("source", "uri", "meta", "reads"),
    [
        (AlarmSource("chime"), CHIME, "", AlarmSource("chime")),
        (AlarmSource("queue"), f"x-rincon-queue:{DEN}#0", "", AlarmSource("queue")),
        (
            AlarmSource("favorite", "FV:2/2"),
            PLAYLIST_URI,
            _reference("Morning Jazz", "object.container.playlistContainer"),
            AlarmSource("favorite", "FV:2/2", title="Morning Jazz"),
        ),
        (
            AlarmSource("favorite", "FV:2/4", title="Ignored"),
            ALBUM_URI,
            _reference("Example Album", "object.container.album.musicAlbum"),
            AlarmSource("favorite", "FV:2/4", title="Example Album"),
        ),
        (
            AlarmSource("stream", uri="http://example.com/live", title="Rock & Roll FM"),
            "x-rincon-mp3radio://example.com/live",
            TITLED.format(escape("Rock & Roll FM")),
            AlarmSource("stream", uri="http://example.com/live", title="Rock & Roll FM"),
        ),
        (
            AlarmSource("stream", uri="https://example.com/live", title="Example FM"),
            "x-rincon-mp3radio://https://example.com/live",
            TITLED.format("Example FM"),
            AlarmSource("stream", uri="https://example.com/live", title="Example FM"),
        ),
        (
            AlarmSource("stream", uri="http://example.com/x", title='Rock <&> "Roll" FM'),
            "x-rincon-mp3radio://example.com/x",
            TITLED.format(escape('Rock <&> "Roll" FM')),
            AlarmSource("stream", uri="http://example.com/x", title='Rock <&> "Roll" FM'),
        ),
    ],
    ids=["chime", "queue", "favorite", "album", "stream", "https", "markup"],
)
def test_each_source_is_sent_as_the_speakers_play_it_and_reads_back(source, uri, meta, reads):
    speaker = Speaker()
    soco_alarms.save_alarm(speaker, alarm(room_uuid=DEN, source=source), ROOMS)
    args = dict(speaker.alarmClock.sent[-1][1])
    assert (args["ProgramURI"], args["ProgramMetaData"]) == (uri, meta)
    assert readable(speaker)[0].source == reads


def test_a_new_alarm_reads_the_favorites_only_for_a_favorite():
    speaker = Speaker()
    soco_alarms.save_alarm(speaker, alarm(), ROOMS)
    assert speaker.browsed == []
    assert sent(speaker) == ["CreateAlarm"]


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"room_uuid": "RINCON_000E58A1B2C601400"}, "room_uuid"),  # no room the hub knows
        ({"source": AlarmSource("favorite", "FV:2/99")}, "source"),  # no such favorite
        ({"source": AlarmSource("other")}, "source"),  # a new alarm has nothing to keep
    ],
)
def test_a_new_alarm_the_hub_cannot_save_is_refused_and_nothing_is_created(change, field):
    speaker = Speaker()
    with pytest.raises(InvalidAlarm) as e:
        soco_alarms.save_alarm(speaker, alarm(**change), ROOMS)
    assert e.value.field == field
    assert "CreateAlarm" not in sent(speaker)


def test_a_changed_alarm_is_updated_in_place_and_keeps_its_play_mode():
    speaker = Speaker(listed("4", PlayMode="SHUFFLE", Volume="10"), listed("5", RoomUUID=DEN))
    changed = alarm(id=4, start="06:00", days=("SA",), volume=40, source=AlarmSource("queue"))
    assert soco_alarms.save_alarm(speaker, changed, ROOMS) == 4
    assert speaker.alarmClock.sent[-1] == (
        "UpdateAlarm",
        [
            ("ID", 4),
            ("StartLocalTime", "06:00:00"),
            ("Duration", "01:00:00"),
            ("Recurrence", "ON_6"),
            ("Enabled", "1"),
            ("RoomUUID", LIVING),
            ("ProgramURI", f"x-rincon-queue:{LIVING}#0"),
            ("ProgramMetaData", ""),
            ("PlayMode", "SHUFFLE"),
            ("Volume", 40),
            ("IncludeLinkedZones", "0"),
        ],
    )
    assert [a.id for a in readable(speaker)] == [4, 5]
    assert speaker.alarmClock.alarms["5"] == listed("5", RoomUUID=DEN)


def test_what_a_change_leaves_as_it_was_is_sent_back_as_the_speaker_had_it():
    # Set in the Sonos app or by SoCo: seconds, a recurrence the hub would spell otherwise, and a
    # source the hub has no name for.
    podcast = _reference("A Podcast", "object.item.audioItem.podcast")
    speaker = Speaker(
        listed(
            "4",
            StartTime="07:00:41",
            Duration="00:20:30",
            Recurrence="ON_0123456",
            ProgramURI="x-sonosapi-hls:EXAMPLE",
            ProgramMetaData=podcast,
        )
    )
    (before,) = readable(speaker)
    change = alarm(id=4, source=AlarmSource("other"), enabled=False)  # and an hour long
    soco_alarms.save_alarm(speaker, change, ROOMS)
    args = dict(speaker.alarmClock.sent[-1][1])
    assert args["StartLocalTime"] == "07:00:41"
    assert args["Duration"] == "01:00:00"  # changed
    assert (args["ProgramURI"], args["ProgramMetaData"]) == ("x-sonosapi-hls:EXAMPLE", podcast)
    assert args["Recurrence"] == "ON_0123456"
    assert args["Enabled"] == "0"
    (after,) = readable(speaker)
    assert after == Alarm(**(before.__dict__ | {"enabled": False, "duration": "01:00"}))


def test_a_change_keeps_a_duration_left_as_it_was_to_the_second():
    speaker = Speaker(listed("4", Duration="00:20:30"))
    soco_alarms.save_alarm(speaker, alarm(id=4, duration="00:20", volume=5), ROOMS)
    assert dict(speaker.alarmClock.sent[-1][1])["Duration"] == "00:20:30"


def test_the_same_music_keeps_the_metadata_the_speakers_had_for_it():
    # E.g. set in the Sonos app: the favorite's URI, with metadata of the app's own.
    speaker = Speaker(listed("4", ProgramURI=PLAYLIST_URI, ProgramMetaData="<app/>"))
    (before,) = readable(speaker)
    soco_alarms.save_alarm(speaker, replace(before, enabled=False), ROOMS)  # switched off
    args = dict(speaker.alarmClock.sent[-1][1])
    assert (args["ProgramURI"], args["ProgramMetaData"]) == (PLAYLIST_URI, "<app/>")
    # Other music takes its own.
    soco_alarms.save_alarm(speaker, alarm(id=4, source=AlarmSource("favorite", "FV:2/4")), ROOMS)
    args = dict(speaker.alarmClock.sent[-1][1])
    assert args["ProgramMetaData"] == _reference(
        "Example Album", "object.container.album.musicAlbum"
    )


def test_the_queue_of_another_room_is_that_rooms():
    speaker = Speaker(listed("4", ProgramURI=f"x-rincon-queue:{LIVING}#0"))
    soco_alarms.save_alarm(speaker, alarm(id=4, room_uuid=DEN, source=AlarmSource("queue")), ROOMS)
    assert dict(speaker.alarmClock.sent[-1][1])["ProgramURI"] == f"x-rincon-queue:{DEN}#0"


def test_other_keeps_the_source_the_alarm_has():
    speaker = Speaker(listed("4", ProgramURI=PLAYLIST_URI, ProgramMetaData="<meta/>"))
    soco_alarms.save_alarm(speaker, alarm(id=4, source=AlarmSource("other")), ROOMS)
    args = dict(speaker.alarmClock.sent[-1][1])
    assert (args["ProgramURI"], args["ProgramMetaData"]) == (PLAYLIST_URI, "<meta/>")
    assert speaker.browsed == []  # no favorite asked for: the speaker's own values went back


def test_a_change_may_keep_a_room_the_hub_does_not_know_but_not_move_to_one():
    gone = "RINCON_000E58A1B2C601400"  # e.g. a speaker the hub no longer finds
    speaker = Speaker(listed("4", RoomUUID=gone))
    soco_alarms.save_alarm(speaker, alarm(id=4, room_uuid=gone, enabled=False), ROOMS)
    assert dict(speaker.alarmClock.sent[-1][1])["RoomUUID"] == gone
    speaker = Speaker(listed("4"))
    with pytest.raises(InvalidAlarm) as e:
        soco_alarms.save_alarm(speaker, alarm(id=4, room_uuid=gone), ROOMS)
    assert e.value.field == "room_uuid"
    assert "UpdateAlarm" not in sent(speaker)


def test_a_change_to_an_alarm_that_is_gone_is_an_unknown_item_and_sends_nothing():
    speaker = Speaker(listed("4"))
    with pytest.raises(UnknownItem):
        soco_alarms.save_alarm(speaker, alarm(id=5), ROOMS)
    assert sent(speaker) == ["ListAlarms"]


def test_an_alarm_the_speaker_refuses_is_its_upnp_fault():
    speaker = Speaker()
    fault = SoCoUPnPException("UPnP Error 801 received", "801", "<x/>")
    speaker.alarmClock.refuse["CreateAlarm"] = fault
    with pytest.raises(SoCoUPnPException):
        soco_alarms.save_alarm(speaker, alarm(), ROOMS)


@pytest.mark.parametrize("reply", [True, {"AssignedID": ""}, {"AssignedID": "x"}])
def test_a_creation_without_the_new_id_is_unreadable(reply, monkeypatch):
    speaker = Speaker()
    monkeypatch.setattr(speaker.alarmClock, "CreateAlarm", lambda args: reply)
    with pytest.raises(SoCoException):
        soco_alarms.save_alarm(speaker, alarm(), ROOMS)


@pytest.mark.parametrize(
    "change",
    [
        {"start": "7:00"},
        {"duration": "1:00"},
        {"days": ("SU", "MO")},
        {"duration": ""},
        {"volume": 101},
        {"source": AlarmSource("stream", uri="ftp://example.com/x")},
    ],
)
def test_an_alarm_out_of_shape_is_a_value_error_and_nothing_is_sent(change):
    speaker = Speaker(listed("4"))
    with pytest.raises(ValueError):
        soco_alarms.save_alarm(speaker, alarm(**change), ROOMS)
    assert sent(speaker) == []


# -- turning one on or off ---------------------------------------------------------------------


def test_switching_an_alarm_sends_back_everything_else_as_the_speakers_have_it():
    attributes = listed(
        "4",
        StartTime="07:00:41",
        Duration="00:20:30",
        Recurrence="ON_0123456",
        ProgramURI=PLAYLIST_URI,
        ProgramMetaData="<app/>",
        PlayMode="SHUFFLE",
        Volume="35",
        IncludeLinkedZones="1",
    )
    speaker = Speaker(attributes, listed("5", RoomUUID=DEN))
    soco_alarms.set_alarm_enabled(speaker, 4, False)
    assert speaker.alarmClock.sent[-1] == (
        "UpdateAlarm",
        [
            ("ID", 4),
            ("StartLocalTime", "07:00:41"),
            ("Duration", "00:20:30"),
            ("Recurrence", "ON_0123456"),
            ("Enabled", "0"),
            ("RoomUUID", LIVING),
            ("ProgramURI", PLAYLIST_URI),
            ("ProgramMetaData", "<app/>"),
            ("PlayMode", "SHUFFLE"),
            ("Volume", "35"),
            ("IncludeLinkedZones", "1"),
        ],
    )
    assert speaker.alarmClock.alarms["4"] == attributes | {"Enabled": "0"}
    assert speaker.alarmClock.alarms["5"] == listed("5", RoomUUID=DEN)
    assert speaker.browsed == []  # nothing but the alarm list read


@pytest.mark.parametrize("alarm_id", [5, 6])
def test_switching_an_alarm_that_is_gone_or_unreadable_is_an_unknown_item(alarm_id):
    speaker = Speaker(listed("4"), listed("6", Recurrence="SOMETIMES"))
    with pytest.raises(UnknownItem):
        soco_alarms.set_alarm_enabled(speaker, alarm_id, True)
    assert sent(speaker) == ["ListAlarms"]


# -- deleting ----------------------------------------------------------------------------------


def test_delete_destroys_the_alarm_by_its_id():
    speaker = Speaker(listed("4"), listed("5", StartTime="08:00:00"))
    soco_alarms.delete_alarm(speaker, 4)
    assert speaker.alarmClock.sent[-1] == ("DestroyAlarm", [("ID", 4)])
    assert [a.id for a in readable(speaker)] == [5]


def test_deleting_an_alarm_that_is_gone_is_an_unknown_item_and_sends_nothing():
    speaker = Speaker(listed("4"))
    with pytest.raises(UnknownItem):
        soco_alarms.delete_alarm(speaker, 5)
    assert sent(speaker) == ["ListAlarms"]
