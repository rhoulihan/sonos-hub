import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime

import pytest

from sonos_hub.gateway import UnknownItem
from sonos_hub.model import Station
from sonos_hub.store import Store


def test_upsert_same_uuid_new_ip_updates_not_duplicates(store):
    store.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    store.upsert_speaker("RINCON_A", "192.168.1.99", "Living Room", "Play:3")
    assert store.speakers() == [("RINCON_A", "192.168.1.99")]


def test_speakers_ordered_by_uuid(store):
    store.upsert_speaker("RINCON_C", "192.168.1.23", "Kitchen", "Play:5")
    store.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    store.upsert_speaker("RINCON_B", "192.168.1.22", "Den", "Play:3")
    assert store.speakers() == [
        ("RINCON_A", "192.168.1.21"),
        ("RINCON_B", "192.168.1.22"),
        ("RINCON_C", "192.168.1.23"),
    ]


def test_speaker_rows_carry_latest_name_and_model(store):
    store.upsert_speaker("RINCON_B", "192.168.1.22", "Den", "Play:3")
    store.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    store.upsert_speaker("RINCON_A", "192.168.1.21", "Patio", "Connect:Amp")
    assert store.speaker_rows() == [
        ("RINCON_A", "192.168.1.21", "Patio", "Connect:Amp"),
        ("RINCON_B", "192.168.1.22", "Den", "Play:3"),
    ]


def test_station_crud(store):
    st = store.add_station("Example FM", "http://example.com/stream")
    assert store.stations() == [st]
    store.delete_station(st.id)
    assert store.stations() == []


def test_add_station_keeps_logo_url(store):
    logo = "http://example.com/logo.png"
    st = store.add_station("Example Radio", "http://example.com/stream", logo)
    assert st == Station(st.id, "Example Radio", "http://example.com/stream", logo)
    assert store.stations() == [st]


def test_update_station(store):
    st = store.add_station("A", "http://a")
    store.update_station(st.id, "B", "http://b", "http://b/logo.png")
    assert store.stations() == [Station(st.id, "B", "http://b", "http://b/logo.png")]


def test_stations_ordered_by_id(store):
    a = store.add_station("Zulu", "http://z")
    b = store.add_station("Alpha", "http://a")
    assert store.stations() == [a, b]


def test_update_missing_station_raises_unknown_item(store):
    with pytest.raises(UnknownItem) as exc:
        store.update_station(42, "A", "http://a", None)
    assert exc.value.item_id == 42


def test_delete_missing_station_raises_unknown_item(store):
    with pytest.raises(UnknownItem) as exc:
        store.delete_station(42)
    assert exc.value.item_id == 42


def test_survives_reopen(tmp_path):
    p = str(tmp_path / "h.db")
    with closing(Store(p)) as s:
        s.add_station("A", "http://a")
    with closing(Store(p)) as s:
        assert s.stations()[0].name == "A"


def test_speakers_survive_reopen(tmp_path):
    p = str(tmp_path / "h.db")
    with closing(Store(p)) as s:
        s.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    with closing(Store(p)) as s:
        assert s.speakers() == [("RINCON_A", "192.168.1.21")]


def test_upsert_records_last_seen(store, settings):
    store.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    with closing(sqlite3.connect(settings.db_path)) as conn:
        (last_seen,) = conn.execute("SELECT last_seen FROM speakers").fetchone()
    assert datetime.fromisoformat(last_seen).tzinfo is not None


def test_usable_from_another_thread(store):
    with ThreadPoolExecutor(max_workers=4) as pool:
        names = [f"Station {i}" for i in range(20)]
        list(pool.map(lambda n: store.add_station(n, "http://a"), names))
    assert sorted(st.name for st in store.stations()) == sorted(names)


def test_uses_wal_journal_mode(store, settings):
    with closing(sqlite3.connect(settings.db_path)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_store_fixture_is_wired_into_app(client, store):
    assert client.app.state.store is store
