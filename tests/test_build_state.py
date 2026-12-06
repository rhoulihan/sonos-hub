import pytest

from sonos_hub.model import Room, Track
from sonos_hub.soco_gateway import RawGroup, RawSpeaker, build_state

STREAM = "x-rincon-mp3radio://example.com/stream"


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
