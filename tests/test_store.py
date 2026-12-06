import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime

import pytest

from sonos_hub.gateway import UnknownItem
from sonos_hub.model import Station
from sonos_hub.store import Store


def test_upsert_same_uuid_new_ip_updates_not_duplicates(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    s.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    s.upsert_speaker("RINCON_A", "192.168.1.99", "Living Room", "Play:3")
    assert s.speakers() == [("RINCON_A", "192.168.1.99")]


def test_speakers_ordered_by_uuid(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    s.upsert_speaker("RINCON_C", "192.168.1.23", "Kitchen", "Play:5")
    s.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    s.upsert_speaker("RINCON_B", "192.168.1.22", "Den", "Play:3")
    assert s.speakers() == [
        ("RINCON_A", "192.168.1.21"),
        ("RINCON_B", "192.168.1.22"),
        ("RINCON_C", "192.168.1.23"),
    ]


def test_speaker_rows_carry_latest_name_and_model(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    s.upsert_speaker("RINCON_B", "192.168.1.22", "Den", "Play:3")
    s.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    s.upsert_speaker("RINCON_A", "192.168.1.21", "Patio", "Connect:Amp")
    assert s.speaker_rows() == [
        ("RINCON_A", "192.168.1.21", "Patio", "Connect:Amp"),
        ("RINCON_B", "192.168.1.22", "Den", "Play:3"),
    ]


def test_station_crud(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    st = s.add_station("KUTX", "https://kut.streamguys1.com/kutx-web")
    assert s.stations() == [st]
    s.delete_station(st.id)
    assert s.stations() == []


def test_add_station_keeps_logo_url(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    st = s.add_station("Example Radio", "http://example.com/stream", "http://example.com/logo.png")
    logo = "http://example.com/logo.png"
    assert st == Station(st.id, "Example Radio", "http://example.com/stream", logo)
    assert s.stations() == [st]


def test_update_station(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    st = s.add_station("A", "http://a")
    s.update_station(st.id, "B", "http://b", "http://b/logo.png")
    assert s.stations() == [Station(st.id, "B", "http://b", "http://b/logo.png")]


def test_stations_ordered_by_id(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    a = s.add_station("Zulu", "http://z")
    b = s.add_station("Alpha", "http://a")
    assert s.stations() == [a, b]


def test_update_missing_station_raises_unknown_item(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    with pytest.raises(UnknownItem) as exc:
        s.update_station(42, "A", "http://a", None)
    assert exc.value.item_id == 42


def test_delete_missing_station_raises_unknown_item(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    with pytest.raises(UnknownItem) as exc:
        s.delete_station(42)
    assert exc.value.item_id == 42


def test_survives_reopen(tmp_path):
    p = str(tmp_path / "h.db")
    Store(p).add_station("A", "http://a")
    assert Store(p).stations()[0].name == "A"


def test_speakers_survive_reopen(tmp_path):
    p = str(tmp_path / "h.db")
    Store(p).upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    assert Store(p).speakers() == [("RINCON_A", "192.168.1.21")]


def test_upsert_records_last_seen(tmp_path):
    p = str(tmp_path / "h.db")
    Store(p).upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    with closing(sqlite3.connect(p)) as conn:
        (last_seen,) = conn.execute("SELECT last_seen FROM speakers").fetchone()
    assert datetime.fromisoformat(last_seen).tzinfo is not None


def test_usable_from_another_thread(tmp_path):
    s = Store(str(tmp_path / "h.db"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        names = [f"Station {i}" for i in range(20)]
        list(pool.map(lambda n: s.add_station(n, "http://a"), names))
    assert sorted(st.name for st in s.stations()) == sorted(names)


def test_uses_wal_journal_mode(tmp_path):
    p = str(tmp_path / "h.db")
    Store(p)
    with closing(sqlite3.connect(p)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_store_fixture_is_wired_into_app(client, store):
    assert client.app.state.store is store
