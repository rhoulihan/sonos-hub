from dataclasses import replace

import pytest

from sonos_hub.model import Room, Track
from sonos_hub.soco_gateway import RawGroup, RawSpeaker, build_state
from sonos_hub.soco_library import parse_hms

STREAM = "x-rincon-mp3radio://example.com/stream"
QUEUE = "x-rincon-queue:RINCON_000E58A1B2C601400#0"


def test_stereo_pair_is_one_room():
    sp = [
        RawSpeaker("L", "1", "Kitchen", "Play:5", 20, False, True, True),
        RawSpeaker("R", "2", "Kitchen", "Play:5", 20, False, False, True),
    ]
    st = build_state(sp, [RawGroup("L", ["L", "R"], "STOPPED", {}, {}, 20)])
    assert list(st.rooms) == ["L"] and st.rooms["L"].member_uuids == ("L", "R")
    assert st.groups[0].room_uuids == ("L",)


def test_empty_metadata_is_none():
    st = build_state(
        [RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, True)],
        [RawGroup("P", ["P"], "STOPPED", {"title": "", "artist": ""}, {}, 10)],
    )
    assert st.groups[0].track.title is None and st.groups[0].track.artist is None


def test_radio_station_name_from_media_info():
    st = build_state(
        [RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, True)],
        [
            RawGroup(
                "P",
                ["P"],
                "PLAYING",
                {"title": "Song"},
                {"uri": STREAM, "channel": "Example FM 101.1"},
                10,
            )
        ],
    )
    assert st.groups[0].track.station == "Example FM 101.1"


@pytest.mark.parametrize(
    ("uri", "station"),
    [
        (STREAM, "Example FM"),  # a radio stream: the channel is the station's name
        ("x-rincon-queue:RINCON_000E58A1B2C601400#0", None),  # the queue: channel is no station
        ("", None),  # no source at all
    ],
)
def test_station_only_for_a_stream_source(uri, station):
    media = {"uri": uri, "channel": "Example FM"}
    st = build_state(
        [RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, True)],
        [RawGroup("P", ["P"], "PLAYING", {"title": "Song"}, media, 10)],
    )
    assert st.groups[0].track.station == station


def test_offline_speaker_kept_as_offline_room():
    st = build_state(
        [RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, False)],
        [RawGroup("P", ["P"], "STOPPED", {}, {}, 10)],
    )
    assert st.rooms["P"].online is False


def test_room_and_group_fields():
    st = build_state(
        [
            RawSpeaker("LR", "192.168.1.21", "Living Room", "Play:3", 35, True, True, True),
            RawSpeaker("D", "192.168.1.22", "Den", "Play:3", 12, False, True, True),
        ],
        [RawGroup("LR", ["LR", "D"], "PAUSED_PLAYBACK", {}, {}, 24)],
    )
    assert st.rooms["LR"] == Room(
        "LR", "Living Room", "Play:3", "192.168.1.21", 35, True, True, ("LR",)
    )
    (group,) = st.groups
    assert (group.coordinator_uuid, group.room_uuids) == ("LR", ("LR", "D"))
    assert (group.transport, group.group_volume) == ("PAUSED_PLAYBACK", 24)
    assert (group.shuffle, group.repeat, group.crossfade, group.sleep_remaining_s) == (None,) * 4


def test_a_groups_play_modes_are_its_coordinators():
    st = build_state(
        [RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, True)],
        [RawGroup("P", ["P"], "PLAYING", {}, {}, 10, True, "one", False, 1500)],
    )
    group = st.groups[0]
    assert (group.shuffle, group.repeat, group.crossfade, group.sleep_remaining_s) == (
        True,
        "one",
        False,
        1500,
    )
    assert st.to_dict()["groups"][0] | {"track": None} == {
        "coordinator_uuid": "P",
        "room_uuids": ["P"],
        "transport": "PLAYING",
        "track": None,
        "group_volume": 10,
        "shuffle": True,
        "repeat": "one",
        "crossfade": False,
        "sleep_remaining_s": 1500,
        "position_s": None,
        "duration_s": None,
        "position_at": None,
        "queue_position": None,
        "bpm": None,
        "beat_phase_s": None,
        "tempo_source": None,
    }


def test_track_fields_map_and_every_empty_string_is_none():
    info = {
        "title": "Song",
        "artist": "Band",
        "album": "Record",
        "album_art": "http://192.168.1.24:1400/getaa?u=x",
        "uri": "x-file-cifs://nas/song.mp3",
        "position": "0:01:02",
    }
    sp = [RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, True)]
    st = build_state(sp, [RawGroup("P", ["P"], "PLAYING", info, {"channel": ""}, 10)])
    assert st.groups[0].track == Track(
        "Song", "Band", "Record", "http://192.168.1.24:1400/getaa?u=x", "x-file-cifs://nas/song.mp3"
    )
    blank = dict.fromkeys(("title", "artist", "album", "album_art", "uri"), "")
    st = build_state(sp, [RawGroup("P", ["P"], "STOPPED", blank, {"channel": ""}, 10)])
    assert st.groups[0].track == Track()


def test_invisible_member_joins_the_same_named_room_of_its_group():
    sp = [
        RawSpeaker("LR", "1", "Living Room", "Play:3", 20, False, True, True),
        RawSpeaker("KL", "2", "Kitchen", "Play:5", 20, False, True, True),
        RawSpeaker("KR", "3", "Kitchen", "Play:5", 20, False, False, True),
    ]
    st = build_state(sp, [RawGroup("LR", ["LR", "KL", "KR"], "PLAYING", {}, {}, 20)])
    assert st.rooms["LR"].member_uuids == ("LR",)
    assert st.rooms["KL"].member_uuids == ("KL", "KR")
    assert st.groups[0].room_uuids == ("LR", "KL")


def test_group_without_visible_members_is_dropped():
    sp = [
        RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, True),
        RawSpeaker("B", "9", "BRIDGE", "Bridge", 0, False, False, True),
    ]
    groups = [
        RawGroup("P", ["P"], "STOPPED", {}, {}, 10),
        RawGroup("B", ["B"], "STOPPED", {}, {}, 0),
    ]
    st = build_state(sp, groups)
    assert list(st.rooms) == ["P"] and [g.coordinator_uuid for g in st.groups] == ["P"]


def test_invisible_speaker_in_no_group_joins_the_same_named_room():
    # A stereo half missing from the topology: no group lists it, but its room does exist.
    sp = [
        RawSpeaker("L", "1", "Kitchen", "Play:5", 20, False, True, True),
        RawSpeaker("R", "2", "Kitchen", "Play:5", 0, False, False, False),
        RawSpeaker("X", "4", "Unknown", "Play:1", 0, False, False, False),
    ]
    st = build_state(sp, [RawGroup("L", ["L"], "STOPPED", {}, {}, 20)])
    assert list(st.rooms) == ["L"] and st.rooms["L"].member_uuids == ("L", "R")
    assert st.groups[0].room_uuids == ("L",)


# -- stereo pairs by their channel map ----------------------------------------------------------

KL, KR, P = "RINCON_000E58A1B2C501400", "RINCON_000E58A1B2C701400", "RINCON_000E58A1B2C601400"
PAIR = (KL, KR)  # what the pair's ChannelMapSet names: "<KL>:LF,LF;<KR>:RF,RF"


def _kitchen_pair(right_name: str = "Kitchen") -> list[RawSpeaker]:
    return [
        RawSpeaker(KL, "2", "Kitchen", "Play:5", 20, False, True, True, PAIR),
        RawSpeaker(KR, "3", right_name, "Play:5", 20, False, False, True, PAIR),
    ]


def test_a_stereo_partner_joins_the_room_its_channel_map_names_whatever_its_name():
    st = build_state(_kitchen_pair("Cafe"), [RawGroup(KL, [KL, KR], "STOPPED", {}, {}, 20)])
    assert list(st.rooms) == [KL] and st.rooms[KL].member_uuids == (KL, KR)


@pytest.mark.parametrize("order", [[KL, P, KR], [P, KL, KR], [KR, P, KL]])
def test_a_room_named_like_a_stereo_pair_never_takes_its_partner(order):
    # Patio renamed "Kitchen" and grouped with the Kitchen pair: two rooms of one name.
    patio = RawSpeaker(P, "4", "Kitchen", "Connect:Amp", 20, False, True, True)
    st = build_state([*_kitchen_pair(), patio], [RawGroup(KL, order, "STOPPED", {}, {}, 20)])
    assert st.rooms[KL].member_uuids == (KL, KR)
    assert st.rooms[P].member_uuids == (P,)


def test_a_stereo_half_in_no_group_joins_the_room_its_channel_map_names():
    left = _kitchen_pair()[0]
    right = RawSpeaker(KR, "3", "Cafe", "Play:5", 0, False, False, False)  # cached: an old name
    st = build_state([left, right], [RawGroup(KL, [KL], "STOPPED", {}, {}, 20)])
    assert list(st.rooms) == [KL] and st.rooms[KL].member_uuids == (KL, KR)


def test_a_room_is_a_stereo_pair_when_its_channel_map_says_so():
    # Its speakers' ChannelMapSet gives one the left channel and the other the right.
    pair = [replace(s, stereo_pair=True) for s in _kitchen_pair()]
    patio = RawSpeaker(P, "4", "Patio", "Connect:Amp", 20, False, True, True)
    groups = [
        RawGroup(KL, [KL, KR], "STOPPED", {}, {}, 20),
        RawGroup(P, [P], "STOPPED", {}, {}, 20),
    ]
    st = build_state([*pair, patio], groups)
    assert (st.rooms[KL].stereo_pair, st.rooms[P].stereo_pair) == (True, False)
    assert st.to_dict()["rooms"][KL]["stereo_pair"] is True


def test_speakers_folded_in_by_name_or_by_a_map_without_left_and_right_are_no_stereo_pair():
    # A home theatre's satellites go by their name; a Sub bonded to a speaker is in its channel
    # map, but as the subwoofer ("<uuid>:LF,RF;<sub>:SW,SW"): neither is a stereo pair.
    sub = [
        RawSpeaker(KL, "2", "Kitchen", "Play:5", 20, False, True, True, PAIR),
        RawSpeaker(KR, "3", "Kitchen", "Sub", 20, False, False, True, PAIR),
    ]
    st = build_state(sub, [RawGroup(KL, [KL, KR], "STOPPED", {}, {}, 20)])
    assert st.rooms[KL].member_uuids == (KL, KR) and st.rooms[KL].stereo_pair is False


# -- position, duration and the queue position ---------------------------------------------------


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("0:02:41", 161),
        ("00:30:00", 1800),  # two-digit hours, as the sleep timer has them
        ("12:00:05", 43205),
        ("0:03:25.000", 205),  # DIDL allows a fraction of a second
        ("0:00:00", 0),
        ("NOT_IMPLEMENTED", None),  # line-in, TV audio
        ("", None),
        (None, None),
        ("PARTY:1:2:3", None),
        ("0:61:00", None),
        ("1:2", None),
        ("-0:01:00", None),
        ("0:\u0661\u0662:00", None),  # digits, but not ASCII ones
    ],
)
def test_h_mm_ss_is_read_as_seconds_and_anything_else_as_none(text, seconds):
    assert parse_hms(text) == seconds


def _timing(transport: str, info: dict, media: dict, read_at: float | None = 1_700_000_000.5):
    st = build_state(
        [RawSpeaker("P", "3", "Patio", "Connect:Amp", 10, False, True, True)],
        [RawGroup("P", ["P"], transport, info, media, 10, read_at=read_at)],
    )
    g = st.groups[0]
    return g.position_s, g.duration_s, g.position_at, g.queue_position


def test_a_queue_track_has_its_position_length_and_place_in_the_queue():
    info = {"position": "0:01:02", "duration": "0:02:41", "playlist_position": "3"}
    assert _timing("PLAYING", info, {"uri": QUEUE}) == (62, 161, 1_700_000_000.5, 3)


def test_a_stream_has_a_position_but_no_length_and_no_queue_position():
    # Sonos reports a stream's duration as 0:00:00 and its track number as 1.
    info = {"position": "0:05:12", "duration": "0:00:00", "playlist_position": "1"}
    assert _timing("PLAYING", info, {"uri": STREAM}) == (312, None, 1_700_000_000.5, None)


def test_a_track_played_on_its_own_has_its_length_but_no_queue_position():
    """A file or a single track played straight from its URI, not from the queue."""
    info = {"position": "0:00:30", "duration": "0:03:00", "playlist_position": "1"}
    media = {"uri": "x-file-cifs://nas.example/music/track.mp3"}
    assert _timing("PLAYING", info, media) == (30, 180, 1_700_000_000.5, None)


def test_a_queue_track_of_no_length_has_none():
    info = {"position": "0:00:04", "duration": "0:00:00", "playlist_position": "2"}
    assert _timing("PLAYING", info, {"uri": QUEUE}) == (4, None, 1_700_000_000.5, 2)


@pytest.mark.parametrize("number", ["0", "", "NOT_IMPLEMENTED", "-1", "x"])
def test_no_track_number_is_no_queue_position(number):
    info = {"position": "0:00:00", "duration": "0:03:00", "playlist_position": number}
    assert _timing("STOPPED", info, {"uri": QUEUE})[3] is None


def test_line_in_has_no_position_and_so_no_time_of_reading():
    info = {"position": "NOT_IMPLEMENTED", "duration": "NOT_IMPLEMENTED", "playlist_position": "1"}
    media = {"uri": "x-rincon-stream:RINCON_000E58A1B2C601400"}
    assert _timing("PLAYING", info, media) == (None, None, None, None)


def test_a_group_nobody_could_read_has_no_timing():
    assert _timing("STOPPED", {}, {}, read_at=None) == (None, None, None, None)
