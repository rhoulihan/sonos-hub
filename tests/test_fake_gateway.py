import json

import pytest

from sonos_hub.discovery import SpeakerInfo
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.gateway import SonosGateway, SpeakerUnreachable, UnknownItem, UnknownRoom
from sonos_hub.model import QueueItem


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
