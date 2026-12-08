import json
from dataclasses import replace

import pytest

from sonos_hub import gateway as gateway_module
from sonos_hub.discovery import SpeakerInfo
from sonos_hub.fake_gateway import PLACEHOLDER_ARTIST, PLACEHOLDER_LENGTH_S, FakeGateway
from sonos_hub.gateway import (
    CannotPair,
    InvalidAlarm,
    NotSupported,
    SonosGateway,
    SpeakerUnreachable,
    UnknownItem,
    UnknownRoom,
    separated_name,
)
from sonos_hub.model import (
    Alarm,
    AlarmList,
    AlarmSource,
    LineIn,
    QueueItem,
    RoomSettings,
    Separated,
)

MIX, SONG = "spotify:playlist:EXAMPLEMIX", "spotify:track:EXAMPLETRACK"


def _uuid(g: FakeGateway, name: str) -> str:
    return next(u for u, r in g.snapshot().rooms.items() if r.name == name)


def test_seed_has_four_rooms_two_groups():
    s = FakeGateway().snapshot()
    assert {r.name for r in s.rooms.values()} == {"Living Room", "Den", "Kitchen", "Patio"}
    assert len(s.groups) == 2


def test_seed_defaults():
    g = FakeGateway()
    s = g.snapshot()
    assert all(r.volume == 20 and r.online for r in s.rooms.values())
    assert all(grp.transport == "STOPPED" for grp in s.groups)
    living = next(grp for grp in s.groups if grp.coordinator_uuid == _uuid(g, "Living Room"))
    assert set(living.room_uuids) == {_uuid(g, n) for n in ("Living Room", "Den", "Kitchen")}
    assert len(g.favorites()) == 2
    assert g.queue(_uuid(g, "Patio")) == []


def test_fake_satisfies_protocol():
    assert isinstance(FakeGateway(), SonosGateway)


def test_unjoin_creates_own_group_and_notifies():
    g = FakeGateway()
    calls = []
    g.subscribe(lambda: calls.append(1))
    kitchen = _uuid(g, "Kitchen")
    g.unjoin(kitchen)
    assert len(g.snapshot().groups) == 3 and calls == [1]


def test_join_moves_room_into_coordinators_group():
    g = FakeGateway()
    patio, living = _uuid(g, "Patio"), _uuid(g, "Living Room")
    g.join(patio, living)
    groups = g.snapshot().groups
    assert len(groups) == 1 and patio in groups[0].room_uuids


def test_volume_clamped_0_100():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.set_volume(patio, 140)
    assert g.snapshot().rooms[patio].volume == 100
    g.set_volume(patio, -5)
    assert g.snapshot().rooms[patio].volume == 0


def test_offline_speaker_raises_with_room_name():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.offline.add(patio)
    with pytest.raises(SpeakerUnreachable) as e:
        g.play(patio)
    assert e.value.room_name == "Patio"
    assert g.snapshot().rooms[patio].online is False


def test_rename_room_renames_it_records_the_call_and_notifies():
    g = FakeGateway()
    changes = []
    g.subscribe(lambda: changes.append(1))
    patio = _uuid(g, "Patio")
    g.rename_room(patio, "Garden")
    assert g.snapshot().rooms[patio].name == "Garden"
    assert g.calls == [("rename_room", patio, "Garden")] and changes == [1]
    assert "Garden" in {s.name for s in g.discover("192.168.1.0/24")}


FLAT = RoomSettings(0, 0, True, 0, True, False, None)  # every room's settings at the start


def test_room_settings_start_flat_and_only_line_in_speakers_have_a_line_in(monkeypatch):
    # As its device description would say: the Play:5 (Kitchen) and Connect:Amp (Patio) list
    # AudioIn, the Play:3s don't. Autoplay is not offered, so it is not read.
    monkeypatch.setattr(gateway_module, "AUTOPLAY_VERIFIED", False)
    g = FakeGateway()
    line_in = LineIn("Audio Component", 4, None, None, None, None)  # autoplay unread: not offered
    assert g.room_settings(_uuid(g, "Den")) == FLAT
    assert g.room_settings(_uuid(g, "Living Room")) == FLAT
    assert g.room_settings(_uuid(g, "Kitchen")).line_in == line_in
    assert g.room_settings(_uuid(g, "Patio")) == RoomSettings(0, 0, True, 0, True, False, line_in)


def test_update_room_settings_changes_only_what_it_names_records_and_notifies(monkeypatch):
    monkeypatch.setattr(gateway_module, "AUTOPLAY_VERIFIED", True)
    g = FakeGateway()
    changes = []
    g.subscribe(lambda: changes.append(1))
    patio, den = _uuid(g, "Patio"), _uuid(g, "Den")
    g.update_room_settings(patio, {"bass": -4, "balance": 30, "line_in": {"level": 8}})
    g.update_room_settings(patio, {"line_in": {"autoplay_room_uuid": den, "autoplay_volume": 25}})
    after = g.room_settings(patio)
    assert (after.bass, after.treble, after.balance) == (-4, 0, 30)
    assert after.line_in == LineIn("Audio Component", 8, den, 25, False, 25)
    assert g.calls == [
        ("update_room_settings", patio, {"bass": -4, "balance": 30, "line_in": {"level": 8}}),
        (
            "update_room_settings",
            patio,
            {"line_in": {"autoplay_room_uuid": den, "autoplay_volume": 25}},
        ),
    ]
    assert changes == [1, 1]
    assert g.room_settings(den) == FLAT  # each room has its own


def test_autoplay_is_not_supported_until_it_is_offered(monkeypatch):
    monkeypatch.setattr(gateway_module, "AUTOPLAY_VERIFIED", False)
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    with pytest.raises(NotSupported):
        g.update_room_settings(patio, {"bass": 2, "line_in": {"autoplay_volume": None}})
    assert g.room_settings(patio).bass == 0 and g.calls == []


def test_line_in_settings_for_a_room_without_one_are_not_supported():
    g = FakeGateway()
    den = _uuid(g, "Den")
    with pytest.raises(NotSupported):
        g.update_room_settings(den, {"bass": 2, "line_in": {"level": 3}})
    assert g.room_settings(den) == FLAT and g.calls == []


@pytest.mark.parametrize("changes", [{"bass": 11}, {"loudness": "on"}, {"line_in": {"level": 0}}])
def test_update_room_settings_out_of_range_is_a_value_error(changes):
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    with pytest.raises(ValueError):
        g.update_room_settings(patio, changes)
    assert g.calls == []


def test_room_settings_of_an_offline_room_raise():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.offline.add(patio)
    for call in (g.room_settings, lambda u: g.update_room_settings(u, {"bass": 1})):
        with pytest.raises(SpeakerUnreachable) as e:
            call(patio)
        assert e.value.room_name == "Patio"


def test_rename_an_offline_room_raises_and_keeps_its_name():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.offline.add(patio)
    with pytest.raises(SpeakerUnreachable) as e:
        g.rename_room(patio, "Garden")
    assert e.value.room_name == "Patio"
    assert g.snapshot().rooms[patio].name == "Patio" and g.calls == []


def test_party_puts_all_rooms_in_one_group():
    g = FakeGateway()
    g.party()
    assert len(g.snapshot().groups) == 1


def _groups(g: FakeGateway) -> dict[str, set[str]]:
    return {grp.coordinator_uuid: set(grp.room_uuids) for grp in g.snapshot().groups}


def test_party_gathers_into_the_playing_group():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.play(patio)
    g.party()
    assert _groups(g) == {patio: set(g.snapshot().rooms)}


def test_party_leaves_offline_rooms_alone():
    g = FakeGateway()
    living, den, kitchen, patio = (_uuid(g, n) for n in ("Living Room", "Den", "Kitchen", "Patio"))
    g.unjoin(den)
    g.offline.add(den)
    g.party()
    assert _groups(g) == {living: {living, kitchen, patio}, den: {den}}
    assert g.calls[-1] == ("party",)


def test_party_ignores_a_playing_group_whose_coordinator_is_offline():
    g = FakeGateway()
    living, den, kitchen, patio = (_uuid(g, n) for n in ("Living Room", "Den", "Kitchen", "Patio"))
    g.play(patio)
    g.offline.add(patio)
    g.party()
    assert _groups(g) == {living: {living, den, kitchen}, patio: {patio}}


def test_party_in_a_house_without_rooms_does_nothing():
    g = FakeGateway()
    g._rooms.clear()  # no public way to empty the seeded home
    g._groups.clear()
    g.party()
    assert g.snapshot().groups == ()


def test_party_with_no_reachable_coordinator_raises():
    g = FakeGateway()
    g.offline.update(g.snapshot().rooms)
    with pytest.raises(SpeakerUnreachable):
        g.party()
    assert g.calls == []


def test_mutations_recorded_in_calls():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.play(patio)
    g.play_uri(patio, "https://example.com/s", "Test FM", True)
    assert g.calls == [
        ("play", patio),
        ("play_uri", patio, "https://example.com/s", "Test FM", True),
    ]
    grp = next(grp for grp in g.snapshot().groups if grp.coordinator_uuid == patio)
    assert grp.transport == "PLAYING" and grp.track.station == "Test FM"


def test_queue_move_and_remove():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.queues[patio] = [QueueItem(i, t, None, None) for i, t in enumerate("ABC")]
    g.move_in_queue(patio, 0, 2)
    assert [q.title for q in g.queue(patio)] == ["B", "C", "A"]
    g.remove_from_queue(patio, 0)
    assert [(q.index, q.title) for q in g.queue(patio)] == [(0, "C"), (1, "A")]


def test_snapshot_to_dict_is_json_safe():
    g = FakeGateway()
    d = g.snapshot().to_dict()
    assert json.loads(json.dumps(d)) == d
    assert d["rooms"][_uuid(g, "Patio")]["member_uuids"] == [_uuid(g, "Patio")]


def test_discover_finds_the_placeholder_home_without_the_network():
    g = FakeGateway()
    assert sorted(g.discover("192.168.1.0/24"), key=lambda s: s.name) == [
        SpeakerInfo("RINCON_000E58A1B2C401400", "192.168.1.22", "Den", "Play:3"),
        SpeakerInfo("RINCON_000E58A1B2C501400", "192.168.1.23", "Kitchen", "Play:5"),
        SpeakerInfo("RINCON_000E58A1B2C301400", "192.168.1.21", "Living Room", "Play:3"),
        SpeakerInfo("RINCON_000E58A1B2C601400", "192.168.1.24", "Patio", "Connect:Amp"),
    ]


def test_discover_finds_the_current_ip_and_skips_an_offline_speaker():
    g = FakeGateway()
    den, patio = _uuid(g, "Den"), _uuid(g, "Patio")
    g.load([(den, "192.168.1.99")])
    g.offline.add(patio)
    found = {s.name: s.ip for s in g.discover("192.168.1.0/24")}
    assert found == {
        "Den": "192.168.1.99",
        "Kitchen": "192.168.1.23",
        "Living Room": "192.168.1.21",
    }


def test_main_builds_fake_gateway_in_fake_mode(settings, store):
    from sonos_hub.main import build_gateway

    assert isinstance(build_gateway(settings, store), FakeGateway)


def test_client_uses_fake_fixture(client, fake, ids):
    assert client.app.state.gateway is fake
    assert ids["Patio"] == "RINCON_000E58A1B2C601400"


@pytest.mark.parametrize(
    "call",
    [
        lambda g: g.play("NOPE"),
        lambda g: g.set_volume("NOPE", 10),
        lambda g: g.join("NOPE", _uuid(g, "Patio")),
        lambda g: g.join(_uuid(g, "Patio"), "NOPE"),
        lambda g: g.queue("NOPE"),
        lambda g: g.rename_room("NOPE", "Garden"),
        lambda g: g.room_settings("NOPE"),
        lambda g: g.update_room_settings("NOPE", {"bass": 1}),
    ],
)
def test_unknown_room_raises_unknown_room(call):
    g = FakeGateway()
    with pytest.raises(UnknownRoom) as e:
        call(g)
    assert e.value.uuid == "NOPE"
    assert g.calls == []


def test_unknown_favorite_raises_unknown_item():
    g = FakeGateway()
    with pytest.raises(UnknownItem) as e:
        g.play_favorite(_uuid(g, "Patio"), "FV:2/99")
    assert e.value.item_id == "FV:2/99"
    assert g.calls == []


@pytest.mark.parametrize(
    "call",
    [
        lambda g, p: g.play_from_queue(p, 3),
        lambda g, p: g.remove_from_queue(p, -1),
        lambda g, p: g.move_in_queue(p, 5, 0),
        lambda g, p: g.move_in_queue(p, 0, 3),
    ],
)
def test_bad_queue_index_raises_unknown_item(call):
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.queues[patio] = [QueueItem(i, t, None, None) for i, t in enumerate("ABC")]
    with pytest.raises(UnknownItem):
        call(g, patio)
    assert [q.title for q in g.queue(patio)] == ["A", "B", "C"] and g.calls == []


# -- a queue belongs to a group, kept under its coordinator ------------------------------------


def _queue(*titles: str) -> list[QueueItem]:
    return [QueueItem(i, t, None, None) for i, t in enumerate(titles)]


def _titles(g: FakeGateway, uuid: str) -> list[str]:
    return [q.title for q in g.queue(uuid)]


def test_queue_calls_to_a_group_member_act_on_its_coordinators_queue():
    g = FakeGateway()
    living, den, kitchen = (_uuid(g, n) for n in ("Living Room", "Den", "Kitchen"))
    g.queues[living] = _queue("A", "B", "C")
    assert _titles(g, den) == _titles(g, kitchen) == ["A", "B", "C"]
    g.remove_from_queue(den, 0)
    g.move_in_queue(kitchen, 0, 1)
    assert _titles(g, living) == ["C", "B"]
    g.play_from_queue(den, 1)
    g.clear_queue(kitchen)
    assert g.queues == {living: []}
    assert g.calls == [
        ("remove_from_queue", den, 0),
        ("move_in_queue", kitchen, 0, 1),
        ("play_from_queue", den, 1),
        ("clear_queue", kitchen),
    ]
    playing = next(grp for grp in g.snapshot().groups if grp.coordinator_uuid == living)
    assert (playing.transport, playing.track.title) == ("PLAYING", "B")


def test_queue_stays_with_the_group_when_its_coordinator_leaves():
    g = FakeGateway()
    living, den, kitchen = (_uuid(g, n) for n in ("Living Room", "Den", "Kitchen"))
    g.queues[living] = _queue("A", "B")
    g.unjoin(living)
    assert _groups(g)[den] == {den, kitchen}  # Den took over the group, and its queue
    assert _titles(g, kitchen) == ["A", "B"]
    assert g.queue(living) == []


def test_a_room_plays_its_new_groups_queue_and_leaves_without_one():
    g = FakeGateway()
    living, patio = _uuid(g, "Living Room"), _uuid(g, "Patio")
    g.queues[living] = _queue("A")
    g.queues[patio] = _queue("X", "Y")
    g.join(patio, living)
    assert _titles(g, patio) == ["A"]
    g.unjoin(patio)
    assert g.queue(patio) == []
    assert _titles(g, living) == ["A"]


@pytest.mark.parametrize(
    "call",
    [
        lambda g, den: g.queue(den),
        lambda g, den: g.clear_queue(den),
        lambda g, den: g.play_favorite(den, "FV:2/1"),
        lambda g, den: g.play_uri(den, "http://example.com/stream", "Example FM", True),
        lambda g, den: g.play_spotify(den, [SONG], "end"),
    ],
)
def test_group_call_with_its_coordinator_offline_names_the_coordinator(call):
    g = FakeGateway()
    g.offline.add(_uuid(g, "Living Room"))
    with pytest.raises(SpeakerUnreachable) as e:
        call(g, _uuid(g, "Den"))
    assert e.value.room_name == "Living Room"
    assert g.calls == []


def test_group_call_to_an_offline_member_is_answered_by_its_coordinator():
    g = FakeGateway()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    g.queues[living] = _queue("A")
    g.offline.add(den)
    assert _titles(g, den) == ["A"]
    g.play_uri(den, "http://example.com/stream", "Example FM", True)
    playing = next(grp for grp in g.snapshot().groups if grp.coordinator_uuid == living)
    assert (playing.transport, playing.track.station) == ("PLAYING", "Example FM")


# -- Spotify: one queue entry per URI, titled from `spotify_titles` -----------------------------


def _spotify_fake() -> FakeGateway:
    g = FakeGateway()
    g.spotify_titles.update({MIX: "Example Mix", SONG: "Example Song"})
    return g


def _group(g: FakeGateway, coord: str):
    return next(grp for grp in g.snapshot().groups if grp.coordinator_uuid == coord)


def test_play_spotify_replace_queues_the_uris_and_plays_the_first():
    g = _spotify_fake()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    g.queues[living] = _queue("A", "B")
    notified = []
    g.subscribe(lambda: notified.append(1))
    g.play_spotify(den, [MIX, SONG], "replace")
    assert _titles(g, living) == ["Example Mix", "Example Song"]
    playing = _group(g, living)
    assert (playing.transport, playing.track.title) == ("PLAYING", "Example Mix")
    assert g.calls == [("play_spotify", den, [MIX, SONG], "replace")]
    assert notified == [1]


def test_a_spotify_play_has_an_artist_and_the_uri_playing_for_tempo_and_tap():
    g = _spotify_fake()
    patio = _uuid(g, "Patio")
    g.spotify_refused.add(MIX)
    g.play_spotify(patio, [MIX, SONG], "replace")
    playing = _group(g, patio).track
    assert (playing.title, playing.artist, playing.uri) == (
        "Example Song",
        PLACEHOLDER_ARTIST,
        SONG,
    )
    assert [item.artist for item in g.queue(patio)] == [PLACEHOLDER_ARTIST]


def test_a_favorite_play_has_an_artist_and_a_uri_for_tempo_and_tap():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.play_favorite(patio, "FV:2/1")
    playing = _group(g, patio).track
    assert (playing.title, playing.artist) == ("Morning Jazz", PLACEHOLDER_ARTIST)
    assert playing.uri and "FV:2/1" in playing.uri
    assert PLACEHOLDER_ARTIST == "Example Artist"


def test_play_spotify_next_goes_after_the_entry_playing_and_leaves_playback_alone():
    g = _spotify_fake()
    patio = _uuid(g, "Patio")
    g.queues[patio] = _queue("A", "B", "C")
    g.play_from_queue(patio, 0)
    g.play_spotify(patio, [MIX, SONG], "next")
    assert _titles(g, patio) == ["A", "Example Mix", "Example Song", "B", "C"]
    playing = _group(g, patio)
    assert (playing.transport, playing.track.title) == ("PLAYING", "A")


@pytest.mark.parametrize(
    "source",
    [
        lambda g, p: None,  # nothing played yet
        lambda g, p: g.play_uri(p, "http://example.com/stream", "Example FM", True),
        lambda g, p: g.play_favorite(p, "FV:2/2"),
        lambda g, p: (g.play_from_queue(p, 1), g.clear_queue(p), g.play_spotify(p, [MIX], "end")),
    ],
    ids=["none", "radio", "favorite", "queue-cleared"],
)
def test_play_spotify_next_without_a_queue_entry_playing_goes_to_the_front(source):
    g = _spotify_fake()
    patio = _uuid(g, "Patio")
    g.queues[patio] = _queue("A", "B")
    source(g, patio)
    queued = _titles(g, patio)
    g.play_spotify(patio, [SONG], "next")
    assert _titles(g, patio) == ["Example Song", *queued]


@pytest.mark.parametrize(
    ("edit", "order"),
    [
        (lambda g, p: g.remove_from_queue(p, 0), "BCSD"),  # one before it goes
        (lambda g, p: g.remove_from_queue(p, 3), "ABCS"),  # one after it goes
        (lambda g, p: g.remove_from_queue(p, 2), "ABDS"),  # it goes: the next one plays
        (lambda g, p: g.move_in_queue(p, 2, 0), "CSABD"),  # it moves
        (lambda g, p: g.move_in_queue(p, 0, 3), "BCSDA"),  # one moves from before it to after
        (lambda g, p: g.move_in_queue(p, 3, 0), "DABCS"),  # one moves from after it to before
        (lambda g, p: g.move_in_queue(p, 0, 1), "BACSD"),  # one moves, staying before it
    ],
)
def test_play_spotify_next_follows_the_entry_playing_through_queue_edits(edit, order):
    g = _spotify_fake()
    g.spotify_titles[SONG] = "S"
    patio = _uuid(g, "Patio")
    g.queues[patio] = _queue(*"ABCD")
    g.play_from_queue(patio, 2)  # C
    edit(g, patio)
    g.play_spotify(patio, [SONG], "next")
    assert "".join(_titles(g, patio)) == order


def test_play_spotify_end_appends_and_leaves_playback_alone():
    g = _spotify_fake()
    patio = _uuid(g, "Patio")
    g.queues[patio] = _queue("A")
    g.play_spotify(patio, [SONG, MIX], "end")
    assert _titles(g, patio) == ["A", "Example Song", "Example Mix"]
    assert _group(g, patio).transport == "STOPPED"
    assert g.calls == [("play_spotify", patio, [SONG, MIX], "end")]


def test_a_spotify_uri_without_a_title_is_shown_as_itself():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.play_spotify(patio, [SONG], "replace")
    assert _titles(g, patio) == [SONG] and _group(g, patio).track.title == SONG


@pytest.mark.parametrize(
    "uris",
    [[], ["spotify:episode:EXAMPLEEPISODE"], [SONG, "https://tidal.com/browse/album/157273956"]],
)
def test_play_spotify_of_what_sharelink_cant_add_is_not_supported(uris):
    g = _spotify_fake()
    patio = _uuid(g, "Patio")
    g.queues[patio] = _queue("A")
    with pytest.raises(NotSupported):
        g.play_spotify(patio, uris, "replace")
    assert _titles(g, patio) == ["A"] and g.calls == []
    assert _group(g, patio).transport == "STOPPED"


@pytest.mark.parametrize("mode", ["replace", "next", "end"])
@pytest.mark.parametrize("uris", [[SONG], [MIX, SONG]], ids=["one", "all-of-several"])
def test_play_spotify_of_uris_the_fake_speaker_all_refuses_changes_nothing(uris, mode):
    g = _spotify_fake()
    patio = _uuid(g, "Patio")
    g.queues[patio] = _queue("A")
    g.spotify_refused.update(uris)
    with pytest.raises(NotSupported):
        g.play_spotify(patio, uris, mode)
    assert _titles(g, patio) == ["A"] and g.calls == []
    assert _group(g, patio).transport == "STOPPED"


@pytest.mark.parametrize(
    ("mode", "titles"),
    [
        ("replace", ["Example Song", "Third"]),
        ("next", ["Example Song", "Third", "A"]),
        ("end", ["A", "Example Song", "Third"]),
    ],
)
def test_play_spotify_skips_a_uri_the_fake_speaker_refuses_among_several(mode, titles):
    g = _spotify_fake()
    third = "spotify:album:EXAMPLEALBUM"
    g.spotify_titles[third] = "Third"
    patio = _uuid(g, "Patio")
    g.queues[patio] = _queue("A")
    g.spotify_refused.add(MIX)
    assert g.play_spotify(patio, [MIX, SONG, third], mode) == 2  # the URIs that went in
    assert _titles(g, patio) == titles
    assert g.calls == [("play_spotify", patio, [MIX, SONG, third], mode)]
    if mode == "replace":
        assert _group(g, patio).track.title == "Example Song"


# -- play modes and the sleep timer ------------------------------------------------------------


class Clock:
    """The fake's wall clock (epoch seconds) that moves only when told."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _modes(g: FakeGateway, coord: str) -> tuple:
    group = _group(g, coord)
    return group.shuffle, group.repeat, group.crossfade, group.sleep_remaining_s


def test_every_group_starts_with_its_play_modes_off_and_no_sleep_timer():
    g = FakeGateway()
    assert [_modes(g, grp.coordinator_uuid) for grp in g.snapshot().groups] == [
        (False, "off", False, None)
    ] * 2


def test_play_modes_and_the_sleep_timer_are_the_groups_recorded_and_notified():
    clock = Clock()
    g = FakeGateway(clock=clock)
    changes = []
    g.subscribe(lambda: changes.append(1))
    living, den, patio = (_uuid(g, n) for n in ("Living Room", "Den", "Patio"))
    g.set_play_mode(den, True, "one")  # any room of the group: its coordinator's
    g.set_crossfade(living, True)
    g.set_sleep_timer(den, 30)
    assert _modes(g, living) == (True, "one", True, 1800)
    clock.now += 61
    assert _modes(g, living) == (True, "one", True, 1739)  # as read now
    g.set_sleep_timer(living, None)
    assert _modes(g, living) == (True, "one", True, None)
    assert _modes(g, patio) == (False, "off", False, None)  # each group has its own
    assert g.calls == [
        ("set_play_mode", den, True, "one"),
        ("set_crossfade", living, True),
        ("set_sleep_timer", den, 30),
        ("set_sleep_timer", living, None),
    ]
    assert changes == [1] * 4


def test_a_sleep_timer_that_runs_out_pauses_the_group():
    clock = Clock()
    g = FakeGateway(clock=clock)
    patio = _uuid(g, "Patio")
    g.play(patio)
    g.set_sleep_timer(patio, 1)
    clock.now += 59.5
    assert (_group(g, patio).transport, _modes(g, patio)[3]) == ("PLAYING", 1)
    clock.now += 0.5
    assert (_group(g, patio).transport, _modes(g, patio)[3]) == ("PAUSED_PLAYBACK", None)
    g.play(patio)
    assert _group(g, patio).transport == "PLAYING"  # gone: it pauses it no more


def test_a_sleep_timer_that_ran_out_unseen_pauses_nothing_played_after():
    clock = Clock()
    g = FakeGateway(clock=clock)
    patio = _uuid(g, "Patio")
    g.set_sleep_timer(patio, 1)
    clock.now += 120  # no snapshot meanwhile
    g.play(patio)
    assert (_group(g, patio).transport, _modes(g, patio)[3]) == ("PLAYING", None)


def test_a_stream_has_no_shuffle_or_repeat_but_crossfades_and_sleeps():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/stream", "Example FM", True)
    with pytest.raises(NotSupported):
        g.set_play_mode(patio, True, "off")
    g.set_crossfade(patio, True)
    g.set_sleep_timer(patio, 15)
    assert _modes(g, patio) == (False, "off", True, 900)
    assert [call[0] for call in g.calls] == ["play_uri", "set_crossfade", "set_sleep_timer"]


@pytest.mark.parametrize(
    "call",
    [
        lambda g, coord: g.set_play_mode(coord, 1, "all"),
        lambda g, coord: g.set_play_mode(coord, True, "both"),
        lambda g, coord: g.set_crossfade(coord, "on"),
        lambda g, coord: g.set_sleep_timer(coord, 0),
        lambda g, coord: g.set_sleep_timer(coord, 181),
        lambda g, coord: g.set_sleep_timer(coord, False),
    ],
)
def test_play_modes_out_of_range_are_a_value_error_and_change_nothing(call):
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    with pytest.raises(ValueError):
        call(g, patio)
    assert _modes(g, patio) == (False, "off", False, None) and g.calls == []


def test_play_modes_of_a_group_whose_coordinator_is_offline_name_it():
    g = FakeGateway()
    g.offline.add(_uuid(g, "Living Room"))
    with pytest.raises(SpeakerUnreachable) as e:
        g.set_crossfade(_uuid(g, "Den"), True)
    assert e.value.room_name == "Living Room" and g.calls == []


def test_a_room_that_leaves_its_group_takes_none_of_its_play_modes():
    g = FakeGateway()
    living, kitchen = _uuid(g, "Living Room"), _uuid(g, "Kitchen")
    g.set_play_mode(living, True, "all")
    g.unjoin(kitchen)
    assert _modes(g, living)[:2] == (True, "all")
    assert _modes(g, kitchen)[:2] == (False, "off")


def test_a_sleep_timer_that_runs_out_tells_the_listeners_as_a_speakers_event_would():
    clock, wakes, changes = Clock(), [], []
    g = FakeGateway(clock=clock, wake=lambda delay, call: wakes.append((delay, call)))
    patio = _uuid(g, "Patio")
    g.play(patio)
    g.set_sleep_timer(patio, 1)
    g.subscribe(lambda: changes.append(1))
    ((delay, wake_up),) = wakes  # the fake wakes up when the timer is due
    assert delay == 60
    clock.now += 60
    wake_up()
    assert changes == [1]
    assert _group(g, patio).transport == "PAUSED_PLAYBACK"


def test_a_sleep_timer_cancelled_or_restarted_tells_nobody_when_its_old_end_comes():
    clock, wakes, changes = Clock(), [], []
    g = FakeGateway(clock=clock, wake=lambda delay, call: wakes.append((delay, call)))
    patio, living = _uuid(g, "Patio"), _uuid(g, "Living Room")
    g.set_sleep_timer(patio, 1)
    g.set_sleep_timer(patio, None)
    g.set_sleep_timer(living, 1)
    clock.now += 30
    g.set_sleep_timer(living, 1)  # 60 s from now
    g.subscribe(lambda: changes.append(1))
    clock.now += 30
    for _, wake_up in wakes[:2]:
        wake_up()
    assert changes == []
    assert _modes(g, living)[3] == 30


def test_a_sleep_timer_seen_running_out_by_a_reading_tells_the_listeners():
    clock = Clock()
    g = FakeGateway(clock=clock, wake=lambda delay, call: None)
    patio = _uuid(g, "Patio")
    g.set_sleep_timer(patio, 1)
    changes = []
    g.subscribe(lambda: changes.append(1))
    clock.now += 60
    g.snapshot()
    g.snapshot()
    assert changes == [1]  # once: the second reading finds it gone


# -- stereo pairs --------------------------------------------------------------------------------


def _apart() -> FakeGateway:
    """The fake home with every room on its own."""
    g = FakeGateway()
    for name in ("Den", "Kitchen"):
        g.unjoin(_uuid(g, name))
    g.calls.clear()
    return g


def test_two_rooms_paired_become_one_room_named_after_the_left_speaker():
    g = _apart()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    changes = []
    g.subscribe(lambda: changes.append(1))
    g.create_stereo_pair(living, den)
    state = g.snapshot()
    assert sorted(r.name for r in state.rooms.values()) == ["Kitchen", "Living Room", "Patio"]
    pair = state.rooms[living]
    assert (pair.name, pair.member_uuids, pair.stereo_pair) == ("Living Room", (living, den), True)
    assert [grp.room_uuids for grp in state.groups if den in grp.room_uuids] == []
    assert _groups(g)[living] == {living}
    assert g.calls == [("create_stereo_pair", living, den)] and changes == [1]


def test_the_left_speaker_names_the_pair_whichever_room_it_was_opened_from():
    g = _apart()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    g.create_stereo_pair(den, living)
    rooms = g.snapshot().rooms
    assert living not in rooms
    assert (rooms[den].name, rooms[den].member_uuids) == ("Den", (den, living))


def test_a_separated_pair_is_two_rooms_again_each_with_its_name_alone_in_its_group():
    g = _apart()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    g.set_volume(den, 35)
    g.create_stereo_pair(living, den)
    changes = []
    g.subscribe(lambda: changes.append(1))
    assert g.separate_stereo_pair(living) == Separated(den, "Den", False)
    rooms = g.snapshot().rooms
    assert (rooms[living].name, rooms[living].member_uuids) == ("Living Room", (living,))
    assert (rooms[den].name, rooms[den].member_uuids, rooms[den].volume) == ("Den", (den,), 35)
    assert not rooms[living].stereo_pair and not rooms[den].stereo_pair
    assert _groups(g)[living] == {living} and _groups(g)[den] == {den}
    assert g.calls[-1] == ("separate_stereo_pair", living) and changes == [1]


def test_a_paired_speaker_is_no_room_but_discover_still_finds_it():
    g = _apart()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    g.create_stereo_pair(living, den)
    for call in (lambda: g.set_volume(den, 10), lambda: g.room_settings(den)):
        with pytest.raises(UnknownRoom):
            call()
    assert {s.uuid for s in g.discover("192.168.1.0/24")} >= {living, den}


def test_renaming_a_pair_renames_both_its_speakers():
    g = _apart()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    g.create_stereo_pair(living, den)
    g.rename_room(living, "Library")
    found = {s.uuid: s.name for s in g.discover("192.168.1.0/24")}
    assert (found[living], found[den]) == ("Library", "Library")


def _renamed_pair() -> tuple[FakeGateway, str, str]:
    """Living Room and Den paired, then renamed as one: both speakers are called Library."""
    g = _apart()
    living, den = _uuid(g, "Living Room"), _uuid(g, "Den")
    g.create_stereo_pair(living, den)
    g.rename_room(living, "Library")
    return g, living, den


@pytest.mark.parametrize(
    ("names", "name"),
    [
        ({"{den}": "Den"}, "Den"),  # its name before it was paired
        ({}, "Library 2"),  # none remembered
        ({"{den}": "PATIO"}, "Library 2"),  # another room has it now, in any case
    ],
    ids=["remembered", "none", "taken"],
)
def test_a_right_speaker_left_with_the_pairs_name_is_renamed_as_the_pair_separates(names, name):
    g, living, den = _renamed_pair()
    names = {den if k == "{den}" else k: v for k, v in names.items()}
    assert g.separate_stereo_pair(living, names) == Separated(den, name, False)
    rooms = g.snapshot().rooms
    assert (rooms[living].name, rooms[den].name) == ("Library", name)


def test_a_right_speaker_offline_keeps_the_pairs_name_and_the_pair_is_separated():
    g, living, den = _renamed_pair()
    g.offline.add(den)
    assert g.separate_stereo_pair(living, {den: "Den"}) == Separated(den, "Library", True)
    rooms = g.snapshot().rooms
    assert (rooms[living].name, rooms[den].name, rooms[den].online) == ("Library", "Library", False)


@pytest.mark.parametrize(
    ("remembered", "taken", "name"),
    [
        ("Den", ["Library", "Patio"], "Den"),
        (None, ["Library"], "Library 2"),
        ("Patio", ["Library", "patio"], "Library 2"),
        ("library", ["Library"], "Library 2"),  # the pair's own name is taken
        ("", ["Library"], "Library 2"),
        (None, ["Library", "Library 2", "library 3"], "Library 4"),
        (None, ["G" * 30], "G" * 28 + " 2"),  # a name has 30 characters at most
    ],
)
def test_the_name_a_separated_right_speaker_is_given(remembered, taken, name):
    assert separated_name(taken[0], remembered, taken) == name


@pytest.mark.parametrize(
    ("setup", "left", "right", "reason"),
    [
        (
            lambda g: None,
            "Living Room",
            "Kitchen",
            "Living Room is a Play:3 and Kitchen a Play:5: only speakers of the same model pair",
        ),
        (lambda g: g.offline.add(_uuid(g, "Den")), "Living Room", "Den", "Den is offline"),
        (
            lambda g: g.join(_uuid(g, "Den"), _uuid(g, "Patio")),
            "Living Room",
            "Den",
            "Den is grouped with other rooms: ungroup it first",
        ),
        (
            lambda g: g.create_stereo_pair(_uuid(g, "Living Room"), _uuid(g, "Den")),
            "Living Room",
            "Kitchen",
            "Living Room already has more than one speaker",
        ),
    ],
    ids=["models", "offline", "grouped", "paired"],
)
def test_rooms_that_cannot_pair_are_refused_with_the_reason_and_nothing_changes(
    setup, left, right, reason
):
    g = _apart()
    setup(g)
    before, calls = g.snapshot(), list(g.calls)
    with pytest.raises(CannotPair) as e:
        g.create_stereo_pair(_uuid(g, left), _uuid(g, right))
    assert e.value.reason == reason
    assert g.snapshot() == before and g.calls == calls


def test_the_fake_homes_grouped_rooms_cannot_pair_until_ungrouped():
    g = FakeGateway()
    with pytest.raises(CannotPair) as e:
        g.create_stereo_pair(_uuid(g, "Living Room"), _uuid(g, "Den"))
    assert e.value.reason == "Living Room is grouped with other rooms: ungroup it first"


def test_pairing_a_room_with_itself_or_an_unknown_room_changes_nothing():
    g = _apart()
    living = _uuid(g, "Living Room")
    with pytest.raises(ValueError):
        g.create_stereo_pair(living, living)
    for left, right in [(living, "NOPE"), ("NOPE", living)]:
        with pytest.raises(UnknownRoom):
            g.create_stereo_pair(left, right)
    assert g.calls == []


def test_separating_a_room_that_is_no_pair_an_unknown_room_or_an_offline_pair():
    g = _apart()
    living, den, patio = _uuid(g, "Living Room"), _uuid(g, "Den"), _uuid(g, "Patio")
    g.offline.add(patio)  # checked first, as the speakers' check is: a 409, not a 503
    with pytest.raises(CannotPair) as e:
        g.separate_stereo_pair(patio)
    assert e.value.reason == "Patio isn't a stereo pair"
    with pytest.raises(UnknownRoom):
        g.separate_stereo_pair("NOPE")
    g.create_stereo_pair(living, den)
    g.offline.add(living)
    with pytest.raises(SpeakerUnreachable):
        g.separate_stereo_pair(living)
    assert g.calls == [("create_stereo_pair", living, den)]


# -- alarms ------------------------------------------------------------------------------------

LIVING, PATIO = "RINCON_000E58A1B2C301400", "RINCON_000E58A1B2C601400"


def _alarm(**values) -> Alarm:
    fields = {
        "id": None,
        "room_uuid": PATIO,
        "start": "06:30",
        "days": ("MO", "WE"),
        "enabled": True,
        "volume": 30,
        "include_linked": False,
        "source": AlarmSource("queue"),
        "duration": None,
    } | values
    return Alarm(**fields)


def test_the_fake_home_has_two_placeholder_alarms():
    assert FakeGateway().alarms().alarms == (
        Alarm(
            1,
            LIVING,
            "07:00",
            ("MO", "TU", "WE", "TH", "FR"),
            True,
            20,
            False,
            AlarmSource("favorite", "FV:2/1", title="Morning Jazz"),
            "01:00",
        ),
        Alarm(2, PATIO, "08:30", ("SA", "SU"), False, 15, False, AlarmSource("chime"), "00:30"),
    )


def test_alarms_the_hub_cannot_read_are_only_counted():
    g = FakeGateway()
    assert g.alarms().unreadable == 0
    g.unreadable_alarms = 1  # as if one were set in the Sonos app in a way the hub can't read
    assert g.alarms() == AlarmList(tuple(g.alarm_list.values()), 1)


def test_a_new_alarm_gets_the_next_id_and_is_listed_by_time():
    g = FakeGateway()
    assert g.save_alarm(_alarm()) == 3
    assert [a.id for a in g.alarms().alarms] == [3, 1, 2]
    assert g.alarms().alarms[0] == _alarm(id=3)
    assert g.calls[-1] == ("save_alarm", _alarm())


def test_a_favorite_is_saved_with_its_title_and_a_stream_as_given():
    g = FakeGateway()
    g.save_alarm(_alarm(source=AlarmSource("favorite", "FV:2/2")))
    stream = AlarmSource("stream", uri="http://example.com/live", title="Example FM")
    g.save_alarm(_alarm(start="06:45", source=stream))
    sources = {a.id: a.source for a in g.alarms().alarms}
    assert sources[3] == AlarmSource("favorite", "FV:2/2", title="Example Radio")
    assert sources[4] == stream


def test_a_changed_alarm_is_changed_in_place_and_other_keeps_its_source():
    g = FakeGateway()
    assert g.save_alarm(_alarm(id=1, room_uuid=LIVING, source=AlarmSource("other"))) == 1
    (changed,) = (a for a in g.alarms().alarms if a.id == 1)
    assert changed == _alarm(
        id=1, room_uuid=LIVING, source=AlarmSource("favorite", "FV:2/1", title="Morning Jazz")
    )


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"room_uuid": "RINCON_NOPE"}, "room_uuid"),
        ({"source": AlarmSource("favorite", "FV:2/99")}, "source"),
        ({"source": AlarmSource("other")}, "source"),
    ],
)
def test_a_new_alarm_the_hub_cannot_save_is_refused_and_nothing_changes(change, field):
    g = FakeGateway()
    with pytest.raises(InvalidAlarm) as e:
        g.save_alarm(_alarm(**change))
    assert e.value.field == field
    assert len(g.alarms().alarms) == 2


def test_an_alarm_may_keep_a_room_the_hub_does_not_know_but_not_move_to_one():
    g = FakeGateway()
    g.alarm_list[2] = replace(g.alarm_list[2], room_uuid="RINCON_GONE")
    g.save_alarm(replace(g.alarm_list[2], enabled=True))
    assert g.alarm_list[2].enabled
    with pytest.raises(InvalidAlarm):
        g.save_alarm(replace(g.alarm_list[1], room_uuid="RINCON_GONE"))


def test_two_alarms_for_one_room_at_one_time_are_refused_as_the_speakers_do():
    g = FakeGateway()
    with pytest.raises(NotSupported):
        g.save_alarm(_alarm(room_uuid=LIVING, start="07:00"))
    with pytest.raises(NotSupported):
        g.save_alarm(_alarm(id=2, room_uuid=LIVING, start="07:00"))
    g.save_alarm(_alarm(id=1, room_uuid=LIVING, start="07:00", volume=5))  # itself: no clash


def test_changing_or_deleting_an_alarm_that_is_gone_is_an_unknown_item():
    g = FakeGateway()
    with pytest.raises(UnknownItem):
        g.save_alarm(_alarm(id=9))
    with pytest.raises(UnknownItem):
        g.delete_alarm(9)


def test_switching_an_alarm_changes_only_whether_it_is_on():
    g = FakeGateway()
    before = g.alarm_list[2]
    g.set_alarm_enabled(2, True)
    assert g.alarm_list[2] == replace(before, enabled=True)
    assert g.calls[-1] == ("set_alarm_enabled", 2, True)
    with pytest.raises(UnknownItem):
        g.set_alarm_enabled(9, True)


def test_delete_alarm():
    g = FakeGateway()
    g.delete_alarm(1)
    assert [a.id for a in g.alarms().alarms] == [2]
    assert g.calls[-1] == ("delete_alarm", 1)


def test_an_alarm_out_of_shape_is_a_value_error():
    g = FakeGateway()
    with pytest.raises(ValueError):
        g.save_alarm(_alarm(volume=101))
    assert len(g.alarms().alarms) == 2


def test_with_every_room_offline_the_alarms_name_the_first_room_asked():
    g = FakeGateway()
    g.offline = {r.uuid for r in g.snapshot().rooms.values()}
    for call in (
        g.alarms,
        lambda: g.save_alarm(_alarm()),
        lambda: g.delete_alarm(1),
        lambda: g.set_alarm_enabled(1, False),
    ):
        with pytest.raises(SpeakerUnreachable) as e:
            call()
        assert e.value.room_name == "Living Room"
    g.offline = {LIVING}
    assert len(g.alarms().alarms) == 2  # any room will do


# -- position, length and the queue's place ----------------------------------------------------


def _timing(g: FakeGateway, coord: str) -> tuple:
    group = _group(g, coord)
    return group.position_s, group.duration_s, group.position_at, group.queue_position


def test_a_group_that_has_played_nothing_has_no_position():
    g = FakeGateway()
    assert {_timing(g, grp.coordinator_uuid) for grp in g.snapshot().groups} == {(None,) * 4}


def test_the_position_runs_with_the_clock_while_playing_and_stands_while_paused():
    clock = Clock()
    g = FakeGateway(clock=clock)
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/song.mp3", "Song", False)
    assert _timing(g, patio) == (0, PLACEHOLDER_LENGTH_S, 1000.0, None)
    clock.now += 30.6
    assert _timing(g, patio) == (30, PLACEHOLDER_LENGTH_S, 1030.6, None)
    g.pause(patio)
    clock.now += 100
    assert _timing(g, patio)[:3] == (30, PLACEHOLDER_LENGTH_S, 1130.6)  # read now, still 30
    g.play(patio)
    clock.now += 5
    assert _timing(g, patio)[0] == 35


def test_a_track_runs_round_to_its_start_again():
    clock = Clock()
    g = FakeGateway(clock=clock)
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/song.mp3", "Song", False)
    clock.now += PLACEHOLDER_LENGTH_S + 7
    assert _timing(g, patio)[0] == 7


def test_a_stream_runs_on_with_no_length_and_no_place_in_the_queue():
    clock = Clock()
    g = FakeGateway(clock=clock)
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/stream", "Example FM", True)
    clock.now += 4000
    assert _timing(g, patio) == (4000, None, 5000.0, None)


def test_a_queue_entry_has_its_length_and_its_place_from_one():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    g.queues[patio] = [QueueItem(0, "A", None, None, 125), QueueItem(1, "B", None, None)]
    g.play_from_queue(patio, 0)
    assert _timing(g, patio)[1::2] == (125, 1)
    g.play_from_queue(patio, 1)  # one the speaker gave no length: a placeholder's
    assert _timing(g, patio)[1::2] == (PLACEHOLDER_LENGTH_S, 2)
    g.remove_from_queue(patio, 0)
    assert _timing(g, patio)[3] == 1  # the same entry, one place up
    g.clear_queue(patio)
    assert _timing(g, patio)[3] is None


def test_spotify_entries_have_placeholder_lengths():
    g = _spotify_fake()
    patio = _uuid(g, "Patio")
    g.play_spotify(patio, [MIX, SONG], "replace")
    assert [q.duration_s for q in g.queue(patio)] == [PLACEHOLDER_LENGTH_S] * 2
    assert _timing(g, patio)[1::2] == (PLACEHOLDER_LENGTH_S, 1)


def test_a_sleep_timer_that_runs_out_stops_the_position_where_it_ran_out():
    clock = Clock()
    g = FakeGateway(clock=clock, wake=lambda delay, call: None)
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/stream", "Example FM", True)
    g.set_sleep_timer(patio, 1)
    clock.now += 90  # read 30 s after it ran out
    assert _timing(g, patio)[0] == 60
    assert _group(g, patio).transport == "PAUSED_PLAYBACK"


def test_next_and_previous_start_the_track_from_its_beginning():
    clock = Clock()
    g = FakeGateway(clock=clock, wake=lambda delay, call: None)
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/song.mp3", "Song", False)
    clock.now += 40
    g.next(patio)
    assert _timing(g, patio)[0] == 0
    clock.now += 12
    g.previous(patio)
    clock.now += 3
    assert _timing(g, patio)[0] == 3


def test_a_track_that_runs_round_tells_the_listeners_as_a_speakers_event_would():
    clock, wakes, changes = Clock(), [], []
    g = FakeGateway(clock=clock, wake=lambda delay, call: wakes.append((delay, call)))
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/song.mp3", "Song", False)
    g.subscribe(lambda: changes.append(1))
    ((delay, wake_up),) = wakes  # due when the track reaches its end
    assert delay == PLACEHOLDER_LENGTH_S
    clock.now += PLACEHOLDER_LENGTH_S
    wake_up()
    assert changes == [1] and _timing(g, patio)[0] == 0
    assert wakes[-1][0] == PLACEHOLDER_LENGTH_S  # and again at the next end


def test_a_track_end_that_no_longer_comes_tells_nobody():
    clock, wakes, changes = Clock(), [], []
    g = FakeGateway(clock=clock, wake=lambda delay, call: wakes.append((delay, call)))
    patio = _uuid(g, "Patio")
    g.play_uri(patio, "http://example.com/song.mp3", "Song", False)
    clock.now += 100
    g.pause(patio)  # its end is no longer due then
    g.subscribe(lambda: changes.append(1))
    clock.now += PLACEHOLDER_LENGTH_S
    wakes[0][1]()
    assert changes == []
    g.play(patio)
    assert wakes[-1][0] == PLACEHOLDER_LENGTH_S - 100  # due again from where it stood


def test_a_stream_has_no_end_to_wake_for():
    wakes = []
    g = FakeGateway(clock=Clock(), wake=lambda delay, call: wakes.append((delay, call)))
    g.play_uri(_uuid(g, "Patio"), "http://example.com/stream", "Example FM", True)
    assert wakes == []
