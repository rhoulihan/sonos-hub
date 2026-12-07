"""Sonos alarms, as functions of any speaker's SoCo: the household's alarm list is on every
speaker, and the speakers keep it, so alarms go off whether the hub runs or not.

Every AlarmClock action goes out with its explicit argument list, in the order the speakers'
AlarmClock description lists them: SoCo, given none, first fetches that description with a fixed
10 s timeout. ListAlarms reports an alarm's start as StartTime; CreateAlarm and UpdateAlarm take it
as StartLocalTime.

What an alarm plays is its ProgramURI and ProgramMetaData: the Sonos chime is x-rincon-buzzer:0,
a room's queue x-rincon-queue:<its uuid>#0, a Sonos Favorite its resource's URI with its resMD, and
a radio stream what play_uri sends for it (soco_library.radio_source).
"""

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from typing import Any

from soco import SoCo
from soco.data_structures import DidlFavorite
from soco.exceptions import SoCoException

from sonos_hub import soco_library
from sonos_hub.gateway import (
    UnknownItem,
    check_alarm,
    check_alarm_room,
    nothing_to_keep,
    unknown_favorite,
)
from sonos_hub.model import WEEK, Alarm, AlarmSource, Day

CHIME = "x-rincon-buzzer:0"
NEW_PLAY_MODE = "NORMAL"  # a new alarm's: neither shuffle nor repeat
# The speakers' Recurrence keywords, by the days they go off on; anything else is ON_ and the
# days' digits, Sunday 0 to Saturday 6.
_KEYWORDS: dict[str, tuple[Day, ...]] = {
    "DAILY": WEEK,
    "WEEKDAYS": WEEK[:5],
    "WEEKENDS": WEEK[5:],
    "ONCE": (),
}
_KEYWORD_OF = {days: keyword for keyword, days in _KEYWORDS.items()}
_DIGIT: dict[Day, str] = {day: str((number + 1) % 7) for number, day in enumerate(WEEK)}
_DAY_OF = {digit: day for day, digit in _DIGIT.items()}
_ON_DAYS = re.compile(r"ON_[0-6]*")
_TIME = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d")  # "HH:MM:SS", as the speakers have it
_TITLE = "{http://purl.org/dc/elements/1.1/}title"
_UI4_MAX = 2**32 - 1
_ATTRIBUTES = (
    "ID",
    "StartTime",
    "Duration",
    "Recurrence",
    "Enabled",
    "RoomUUID",
    "ProgramURI",
    "ProgramMetaData",
    "PlayMode",
    "Volume",
    "IncludeLinkedZones",
)

Listed = dict[str, str]  # one <Alarm> of ListAlarms' reply: its attributes


# -- days ------------------------------------------------------------------------------------


def recurrence(days: tuple[Day, ...]) -> str:
    """The speakers' Recurrence for an alarm that goes off on `days` (in WEEK's order): a keyword
    where one fits, else ON_ and their digits in order, e.g. ON_135 for Monday, Wednesday and
    Friday."""
    return _KEYWORD_OF.get(days) or "ON_" + "".join(sorted(_DIGIT[day] for day in days))


def days_of(value: str) -> tuple[Day, ...]:
    """The days, in WEEK's order, that the speakers' Recurrence `value` goes off on: () for ONCE
    (and ON_ without days). SoCoException for one the hub doesn't know."""
    if value in _KEYWORDS:
        return _KEYWORDS[value]
    if not _ON_DAYS.fullmatch(value):
        raise SoCoException(f"unknown alarm recurrence: {value!r}")
    digits = set(value.removeprefix("ON_"))
    return tuple(day for day in WEEK if _DIGIT[day] in digits)


# -- reading -----------------------------------------------------------------------------------


def alarms(zone: SoCo) -> tuple[list[Alarm], list[str]]:
    """The household's alarms the hub can read, by start then id, and the IDs of those it can't
    (set in a way it doesn't know), left out: one such alarm hides no other. A list that can't be
    read at all is unreadable (SoCoException, or ET.ParseError). The favorites are read only if
    an alarm may play one."""
    favorites = _Favorites(zone)
    read: list[Alarm] = []
    unreadable: list[str] = []
    for attributes in _list(zone):
        try:
            fields = _fields(attributes)
        except SoCoException:
            unreadable.append(attributes.get("ID", ""))
            continue
        read.append(Alarm(**fields, source=_source(attributes, favorites)))
    return sorted(read, key=lambda alarm: (alarm.start, alarm.id)), unreadable


def _list(zone: SoCo) -> list[Listed]:
    """Each <Alarm> of the speakers' list, as its attributes."""
    reply = zone.alarmClock.ListAlarms([])
    value = reply.get("CurrentAlarmList") if isinstance(reply, dict) else None
    if not isinstance(value, str):  # SoCo gives True for a reply without values
        raise SoCoException("alarm list reply without CurrentAlarmList")
    root = ET.fromstring(value)
    if root.tag != "Alarms":
        raise SoCoException(f"not an alarm list: <{root.tag}>")
    return [dict(element.attrib) for element in root.iter("Alarm")]


def _readable(zone: SoCo, alarm_id: int) -> Listed:
    """Alarm `alarm_id` as the speakers have it. UnknownItem if there is none, or none the hub
    can read: one it doesn't show, it doesn't change."""
    saved = next((a for a in _list(zone) if a.get("ID") == str(alarm_id)), None)
    if saved is None:
        raise UnknownItem(alarm_id)
    try:
        _fields(saved)
    except SoCoException as e:
        raise UnknownItem(alarm_id) from e
    return saved


class _Favorites:
    """The household's Sonos Favorites, read from `zone` at the first need, then kept."""

    def __init__(self, zone: SoCo) -> None:
        self._zone = zone
        self._read: list[DidlFavorite] | None = None

    def __call__(self) -> list[DidlFavorite]:
        if self._read is None:
            self._read = [f for f in soco_library.sonos_favorites(self._zone) if f.resources]
        return self._read


def _fields(attributes: Listed) -> dict[str, Any]:
    """Every field of the Alarm but its source, read from its attributes; SoCoException for one
    missing or of a shape the hub doesn't know."""
    missing = [name for name in _ATTRIBUTES if name not in attributes]
    if missing:
        raise SoCoException(f"alarm without {', '.join(missing)}")
    room = attributes["RoomUUID"]
    if not room:
        raise SoCoException("alarm without a room")
    duration = attributes["Duration"]
    return {
        "id": _alarm_id(attributes["ID"]),
        "room_uuid": room,
        "start": _hours_minutes(attributes["StartTime"]),
        "days": days_of(attributes["Recurrence"]),
        "enabled": _flag(attributes["Enabled"], "Enabled"),
        "volume": max(0, min(100, _whole(attributes["Volume"], "Volume"))),  # as SoCo takes it
        "include_linked": _flag(attributes["IncludeLinkedZones"], "IncludeLinkedZones"),
        "duration": _hours_minutes(duration) if duration else None,
    }


def _source(attributes: Listed, favorites: Callable[[], list[DidlFavorite]]) -> AlarmSource:
    """What the alarm plays: the chime, its room's own queue, a favorite (by its URI, before
    anything else), a radio stream, or else "other", with what its metadata calls it."""
    uri = attributes["ProgramURI"]
    if uri == CHIME:
        return AlarmSource("chime")
    if uri == _queue(attributes["RoomUUID"]):
        return AlarmSource("queue")
    if not uri.startswith("x-rincon-queue:"):  # never a favorite
        for favorite in favorites():
            if favorite.resources[0].uri == uri:
                return AlarmSource("favorite", favorite.item_id, title=favorite.title)
    title = _title(attributes["ProgramMetaData"])
    stream = soco_library.stream_url(uri)
    if stream is not None:
        return AlarmSource("stream", uri=stream, title=title)
    return AlarmSource("other", title=title)


def _title(meta: str) -> str | None:
    """The title the DIDL `meta` gives, if it is DIDL with one."""
    try:
        title = ET.fromstring(meta).find(f".//{_TITLE}") if meta else None
    except ET.ParseError:
        return None
    return title.text or None if title is not None else None


def _queue(room: str) -> str:
    return f"x-rincon-queue:{room}#0"


def _hours_minutes(value: str) -> str:
    """ "HH:MM" of the speakers' "HH:MM:SS"."""
    if not _TIME.fullmatch(value):
        raise SoCoException(f"alarm time is not HH:MM:SS: {value!r}")
    return value[:5]


def _alarm_id(value: str) -> int:
    """An alarm's ID: the speakers' ui4, digits only."""
    if not (value.isascii() and value.isdigit()) or int(value) > _UI4_MAX:
        raise SoCoException("alarm ID is not a ui4")
    return int(value)


def _whole(value: str, name: str) -> int:
    try:
        return int(value)
    except ValueError as e:
        raise SoCoException(f"alarm {name} is not a whole number") from e


def _flag(value: str, name: str) -> bool:
    if value not in ("0", "1"):
        raise SoCoException(f"alarm {name} is neither 0 nor 1")
    return value == "1"


# -- saving and deleting -------------------------------------------------------------------------


def save_alarm(zone: SoCo, alarm: Alarm, rooms: Iterable[str]) -> int:
    """SonosGateway.save_alarm, through `zone`; `rooms` are the rooms the hub knows. A change
    first reads the alarm as the speakers have it: what it leaves as it was (its start, duration
    and days, read as the hub reads them, and its music: the same URI, or an "other" source)
    goes back as they had it."""
    check_alarm(alarm)
    saved = _readable(zone, alarm.id) if alarm.id is not None else None
    check_alarm_room(alarm, rooms, saved["RoomUUID"] if saved else None)
    uri, meta = _program(zone, alarm, saved)
    if saved is not None and saved["ProgramURI"] == uri:  # the same music: as they had it
        meta = saved["ProgramMetaData"]
    args = [
        ("StartLocalTime", _kept(saved, "StartTime", _hours_minutes, alarm.start, _seconds)),
        ("Duration", _kept(saved, "Duration", _duration, alarm.duration, _sent_duration)),
        ("Recurrence", _kept(saved, "Recurrence", days_of, alarm.days, recurrence)),
        ("Enabled", _bit(alarm.enabled)),
        ("RoomUUID", alarm.room_uuid),
        ("ProgramURI", uri),
        ("ProgramMetaData", meta),
        ("PlayMode", saved["PlayMode"] if saved else NEW_PLAY_MODE),
        ("Volume", alarm.volume),
        ("IncludeLinkedZones", _bit(alarm.include_linked)),
    ]
    if alarm.id is not None:
        zone.alarmClock.UpdateAlarm([("ID", alarm.id), *args])
        return alarm.id
    reply = zone.alarmClock.CreateAlarm(args)
    assigned = reply.get("AssignedID") if isinstance(reply, dict) else None
    if not isinstance(assigned, str):
        raise SoCoException("alarm created without its id")
    return _whole(assigned, "AssignedID")


def set_alarm_enabled(zone: SoCo, alarm_id: int, enabled: bool) -> None:
    """SonosGateway.set_alarm_enabled, through `zone`: the alarm read now, and sent back with
    only Enabled changed, everything else as the speakers have it."""
    saved = _readable(zone, alarm_id)
    names = _ATTRIBUTES[2:]  # after ID and StartTime, in the order UpdateAlarm takes them
    zone.alarmClock.UpdateAlarm(
        [
            ("ID", alarm_id),
            ("StartLocalTime", saved["StartTime"]),
            *((name, _bit(enabled) if name == "Enabled" else saved[name]) for name in names),
        ]
    )


def delete_alarm(zone: SoCo, alarm_id: int) -> None:
    """SonosGateway.delete_alarm, through `zone`: an id no alarm the hub can read has is
    UnknownItem, not the speaker's fault."""
    _readable(zone, alarm_id)
    zone.alarmClock.DestroyAlarm([("ID", alarm_id)])


def _program(zone: SoCo, alarm: Alarm, saved: Listed | None) -> tuple[str, str]:
    """The ProgramURI and ProgramMetaData that play the alarm's source."""
    source = alarm.source
    if source.kind == "chime":
        return CHIME, ""
    if source.kind == "queue":
        return _queue(alarm.room_uuid), ""
    if source.kind == "stream":
        return soco_library.radio_source(source.uri or "", source.title or "")
    if source.kind == "favorite":
        favorites = soco_library.sonos_favorites(zone)
        favorite = next((f for f in favorites if f.item_id == source.id and f.resources), None)
        if favorite is None:
            raise unknown_favorite(source.id or "")
        meta = getattr(favorite, "resource_meta_data", None) or ""
        return favorite.resources[0].uri, meta
    if saved is None:  # "other": the alarm's own, kept
        raise nothing_to_keep()
    return saved["ProgramURI"], saved["ProgramMetaData"]


def _kept[T](
    saved: Listed | None, name: str, read: Callable[[str], T], value: T, sent: Callable[[T], str]
) -> str:
    """Attribute `name` of the alarm as `saved`, if it reads as `value`; else `value` as sent."""
    if saved is not None and read(saved[name]) == value:
        return saved[name]
    return sent(value)


def _seconds(start: str) -> str:
    return f"{start}:00"


def _duration(value: str) -> str | None:
    return _hours_minutes(value) if value else None


def _sent_duration(duration: str | None) -> str:
    return "" if duration is None else f"{duration}:00"  # "": until it is stopped


def _bit(value: bool) -> str:
    return "1" if value else "0"
