import dataclasses
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime

import pytest

from sonos_hub.gateway import UnknownItem
from sonos_hub.model import RecentPlay, SpotifyItem, Station
from sonos_hub.store import (
    HISTORY_MAX,
    PENDING_TTL_S,
    SCHEMA_VERSION,
    SpotifyAuthRow,
    Store,
    TempoRow,
)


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


def test_rename_speakers_sets_the_cached_name_of_those_known(store):
    store.upsert_speaker("RINCON_A", "192.168.1.23", "Kitchen", "Play:5")
    store.upsert_speaker("RINCON_B", "192.168.1.25", "Kitchen", "Play:5")
    store.upsert_speaker("RINCON_C", "192.168.1.22", "Den", "Play:3")
    store.rename_speakers(["RINCON_A", "RINCON_B", "RINCON_NEW"], "Cafe")
    assert store.speaker_rows() == [
        ("RINCON_A", "192.168.1.23", "Cafe", "Play:5"),
        ("RINCON_B", "192.168.1.25", "Cafe", "Play:5"),
        ("RINCON_C", "192.168.1.22", "Den", "Play:3"),
    ]  # an unknown uuid is not added: nothing about it is known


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


# -- the schema version --------------------------------------------------------------------------


def _user_version(path) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def test_a_new_database_has_the_schema_version(tmp_path):
    path = tmp_path / "hub.db"
    Store(str(path)).close()
    assert SCHEMA_VERSION == 5 and _user_version(path) == 5


def test_a_database_from_before_the_version_is_kept_and_marked(tmp_path):
    path = tmp_path / "hub.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "CREATE TABLE stations (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
            " url TEXT NOT NULL, logo_url TEXT)"
        )
        conn.execute("INSERT INTO stations (name, url) VALUES ('Example FM', 'http://x/s')")
    store = Store(str(path))
    assert [s.name for s in store.stations()] == ["Example FM"]
    store.close()
    assert _user_version(path) == SCHEMA_VERSION


def test_a_version_1_database_gains_the_spotify_tables_and_keeps_its_rows(tmp_path):
    path = tmp_path / "hub.db"
    with closing(sqlite3.connect(path)) as conn, conn:  # as the version-1 hub left it
        conn.executescript(
            "CREATE TABLE speakers (uuid TEXT PRIMARY KEY, ip TEXT, name TEXT, model TEXT,"
            " last_seen TEXT);"
            "CREATE TABLE stations (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
            " url TEXT NOT NULL, logo_url TEXT);"
            "INSERT INTO speakers VALUES ('RINCON_A', '192.168.1.21', 'Living Room', 'Play:3',"
            " '2026-12-06T10:00:00+00:00');"
            "INSERT INTO stations (name, url) VALUES ('Example FM', 'http://x/s');"
            "PRAGMA user_version = 1;"
        )
    with closing(Store(str(path))) as store:
        assert store.speaker_rows() == [("RINCON_A", "192.168.1.21", "Living Room", "Play:3")]
        assert [s.name for s in store.stations()] == ["Example FM"]
        assert store.spotify_auth() is None
        store.add_pending("state-1", "verifier-1", now=1000.0)
        assert store.take_pending("state-1", now=1000.0) == "verifier-1"
    assert _user_version(path) == SCHEMA_VERSION


def test_a_version_2_database_gains_the_pair_names_and_keeps_its_rows(tmp_path):
    path = tmp_path / "hub.db"
    with closing(Store(str(path))) as store:
        store.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    with closing(sqlite3.connect(path)) as conn, conn:  # as the version-2 hub left it
        conn.executescript(
            "DROP TABLE pair_names; DROP TABLE spotify_history; DROP TABLE tempo_cache;"
            " DROP TABLE hub_settings; PRAGMA user_version = 2;"
        )
    with closing(Store(str(path))) as store:
        assert store.speaker_rows() == [("RINCON_A", "192.168.1.21", "Living Room", "Play:3")]
        assert store.pair_names() == {}
        store.remember_pair_name("RINCON_B", "Den")
        assert store.pair_names() == {"RINCON_B": "Den"}
    assert _user_version(path) == SCHEMA_VERSION


def test_a_version_3_database_gains_the_spotify_history_and_keeps_its_rows(tmp_path):
    path = tmp_path / "hub.db"
    with closing(Store(str(path))) as store:
        store.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
        store.remember_pair_name("RINCON_B", "Den")
        store.save_spotify_auth(_auth())
    with closing(sqlite3.connect(path)) as conn, conn:  # as the version-3 hub left it
        conn.executescript(
            "DROP TABLE spotify_history; DROP TABLE tempo_cache; DROP TABLE hub_settings;"
            " PRAGMA user_version = 3;"
        )
    with closing(Store(str(path))) as store:
        assert store.speaker_rows() == [("RINCON_A", "192.168.1.21", "Living Room", "Play:3")]
        assert store.pair_names() == {"RINCON_B": "Den"}
        assert store.spotify_auth() == _auth()
        assert store.spotify_history() == []
        store.remember_spotify_play(_played(1), 100.0)
        assert store.spotify_history() == [RecentPlay(100.0, _played(1))]
    assert _user_version(path) == SCHEMA_VERSION


def test_a_version_4_database_gains_the_tempo_tables_and_keeps_every_row(tmp_path):
    path = tmp_path / "hub.db"
    with closing(Store(str(path))) as store:
        store.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
        store.add_station("Example FM", "http://radio.example.com/s", None)
        store.save_spotify_auth(_auth())
        store.add_pending("state-1", "verifier-1", now=1000.0)
        store.remember_pair_name("RINCON_B", "Den")
        store.remember_spotify_play(_played(1), 100.0)
    with closing(sqlite3.connect(path)) as conn, conn:  # as the version-4 hub left it
        conn.executescript(
            "DROP TABLE tempo_cache; DROP TABLE hub_settings; PRAGMA user_version = 4;"
        )
    with closing(Store(str(path))) as store:
        assert store.speaker_rows() == [("RINCON_A", "192.168.1.21", "Living Room", "Play:3")]
        assert [s.name for s in store.stations()] == ["Example FM"]
        assert store.spotify_auth() == _auth()
        assert store.pending_states(now=1000.0) == ["state-1"]
        assert store.pair_names() == {"RINCON_B": "Den"}
        assert store.spotify_history() == [RecentPlay(100.0, _played(1))]
        assert store.tempo("dave brubeck\ttake five") is None
        assert store.setting("tempo_lookup") is None
        store.remember_tempo("dave brubeck\ttake five", 172.3, "deezer", 2000.0)
        store.set_setting("tempo_lookup", "false")
    with closing(Store(str(path))) as store:
        assert store.tempo("dave brubeck\ttake five") == TempoRow(172.3, "deezer", 2000.0)
        assert store.setting("tempo_lookup") == "false"
    assert _user_version(path) == SCHEMA_VERSION


def test_a_migration_that_fails_is_undone_whole(tmp_path):
    path = tmp_path / "hub.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        # Version 2 creates spotify_auth, then fails on a spotify_pending that is already there.
        conn.executescript("CREATE TABLE spotify_pending (x); PRAGMA user_version = 1;")
    with pytest.raises(sqlite3.OperationalError, match="spotify_pending already exists"):
        Store(str(path))
    assert _user_version(path) == 1
    with closing(sqlite3.connect(path)) as conn:
        tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master")}
    assert "spotify_auth" not in tables


def test_a_database_from_a_newer_hub_is_refused(tmp_path):
    path = tmp_path / "hub.db"
    newer = SCHEMA_VERSION + 1
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA user_version = {newer}")
    with pytest.raises(RuntimeError, match=rf"schema version {newer}.*knows {SCHEMA_VERSION}"):
        Store(str(path))
    assert _user_version(path) == newer  # left as it was


# -- Spotify sign-in -----------------------------------------------------------------------------


def _auth(**changes) -> SpotifyAuthRow:
    row = SpotifyAuthRow(
        refresh_token="refresh-1",
        access_token="access-1",
        access_expires_at=4600.0,
        authorised_at=1000.0,
        display_name="Demo User",
    )
    return dataclasses.replace(row, **changes)


def test_spotify_auth_is_none_until_saved(store):
    assert store.spotify_auth() is None


def test_spotify_auth_is_one_row_the_last_saved(store, settings):
    store.save_spotify_auth(_auth())
    store.save_spotify_auth(_auth(access_token="access-2", access_expires_at=8200.0))
    assert store.spotify_auth() == _auth(access_token="access-2", access_expires_at=8200.0)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM spotify_auth").fetchone()[0] == 1


def test_spotify_auth_survives_reopen(tmp_path):
    p = str(tmp_path / "h.db")
    with closing(Store(p)) as s:
        s.save_spotify_auth(_auth())
    with closing(Store(p)) as s:
        assert s.spotify_auth() == _auth()


def test_clear_spotify_auth(store):
    store.save_spotify_auth(_auth())
    store.clear_spotify_auth()
    assert store.spotify_auth() is None
    store.clear_spotify_auth()  # clearing nothing is fine


def test_spotify_auth_row_repr_hides_the_tokens():
    text = repr(_auth())
    assert "refresh-1" not in text and "access-1" not in text
    assert "Demo User" in text


def test_a_pending_sign_in_is_taken_once(store):
    store.add_pending("state-1", "verifier-1", now=1000.0)
    assert store.take_pending("state-1", now=1001.0) == "verifier-1"
    assert store.take_pending("state-1", now=1002.0) is None


def test_an_unknown_pending_state_is_none_and_leaves_the_others(store):
    store.add_pending("state-1", "verifier-1", now=1000.0)
    assert store.take_pending("state-2", now=1001.0) is None
    assert store.take_pending("state-1", now=1002.0) == "verifier-1"


def test_a_pending_sign_in_older_than_ten_minutes_is_ignored(store):
    assert PENDING_TTL_S == 600
    store.add_pending("fresh", "verifier-1", now=1000.0)
    store.add_pending("stale", "verifier-2", now=1000.0)
    assert store.take_pending("fresh", now=1000.0 + 600) == "verifier-1"
    assert store.take_pending("stale", now=1000.0 + 601) is None


def test_pending_states_are_the_live_ones_newest_first(store):
    store.add_pending("old", "v0", now=1000.0)
    store.add_pending("a", "v1", now=1500.0)
    store.add_pending("b", "v2", now=1550.0)
    assert store.pending_states(now=1500.0) == ["b", "a", "old"]
    assert store.pending_states(now=1700.0) == ["b", "a"]  # "old" is 700 s old


def test_only_the_newest_ten_pending_sign_ins_are_kept(store):
    for n in range(12):
        store.add_pending(f"state-{n}", f"verifier-{n}", now=1000.0 + n // 4)  # ties too
    assert store.pending_states(now=1005.0) == [f"state-{n}" for n in range(11, 1, -1)]
    assert store.take_pending("state-1", now=1005.0) is None
    assert store.take_pending("state-2", now=1005.0) == "verifier-2"


# -- stereo pairs' right speakers' names ---------------------------------------------------------


def test_a_pair_name_is_remembered_by_speaker_the_last_one_kept(store):
    assert store.pair_names() == {}
    store.remember_pair_name("RINCON_B", "Den")
    store.remember_pair_name("RINCON_C", "Kitchen")
    store.remember_pair_name("RINCON_B", "Study")
    assert store.pair_names() == {"RINCON_B": "Study", "RINCON_C": "Kitchen"}


def test_a_pair_name_is_forgotten_and_an_unknown_one_is_no_error(store):
    store.remember_pair_name("RINCON_B", "Den")
    store.forget_pair_name("RINCON_B")
    store.forget_pair_name("RINCON_NOPE")
    assert store.pair_names() == {}


def test_pair_names_survive_reopen(tmp_path):
    path = str(tmp_path / "hub.db")
    with closing(Store(path)) as store:
        store.remember_pair_name("RINCON_B", "Den")
    with closing(Store(path)) as store:
        assert store.pair_names() == {"RINCON_B": "Den"}


# -- what the hub played on Spotify, for Recent --------------------------------------------------


def _played(n: int, title: str | None = None) -> SpotifyItem:
    uri = f"spotify:playlist:examplemix{n:012d}"
    return SpotifyItem(uri, "playlist", title or f"Example Mix {n}", "Demo User", None)


def test_spotify_history_is_empty_at_first(store):
    assert store.spotify_history() == []


def test_spotify_plays_are_listed_newest_first_with_all_they_hold(store):
    song = SpotifyItem(
        "spotify:track:demotrack0000000000001",
        "track",
        "Demo Song 1",
        "Demo Artist",
        "https://images.example.com/demo-album-640.jpg",
    )
    liked = SpotifyItem("liked", "liked", "Liked Songs", None, None)
    store.remember_spotify_play(_played(1), 100.0)
    store.remember_spotify_play(song, 300.0)
    store.remember_spotify_play(liked, 200.0)
    assert store.spotify_history() == [
        RecentPlay(300.0, song),
        RecentPlay(200.0, liked),
        RecentPlay(100.0, _played(1)),
    ]


def test_a_uri_played_again_moves_to_its_newest_play_as_it_is_now(store):
    store.remember_spotify_play(_played(1), 100.0)
    store.remember_spotify_play(_played(2), 200.0)
    store.remember_spotify_play(_played(1, "Example Mix, renamed"), 300.0)
    assert store.spotify_history() == [
        RecentPlay(300.0, _played(1, "Example Mix, renamed")),
        RecentPlay(200.0, _played(2)),
    ]


def test_only_the_newest_50_plays_are_kept(store):
    assert HISTORY_MAX == 50
    for n in range(HISTORY_MAX + 5):
        store.remember_spotify_play(_played(n), 1000.0 + n)
    history = store.spotify_history()
    assert len(history) == HISTORY_MAX
    assert history[0] == RecentPlay(1054.0, _played(54))
    assert history[-1] == RecentPlay(1005.0, _played(5))  # the older ones are gone


def test_forget_spotify_history_clears_it(store):
    store.remember_spotify_play(_played(1), 100.0)
    store.remember_spotify_play(_played(2), 200.0)
    store.forget_spotify_history()
    assert store.spotify_history() == []


def test_spotify_history_survives_reopen(tmp_path):
    path = str(tmp_path / "hub.db")
    with closing(Store(path)) as store:
        store.remember_spotify_play(_played(1), 100.0)
    with closing(Store(path)) as store:
        assert store.spotify_history() == [RecentPlay(100.0, _played(1))]


# -- the tempo cache and the hub's settings ------------------------------------------------------


def test_a_tempo_is_none_until_remembered(store):
    assert store.tempo("demo artist\tdemo song 1") is None


def test_a_tempo_is_remembered_by_key_a_miss_as_none(store):
    store.remember_tempo("demo artist\tdemo song 1", 120.0, "deezer", 1000.0)
    store.remember_tempo("demo artist\tdemo song 2", None, "deezer", 1001.0)
    assert store.tempo("demo artist\tdemo song 1") == TempoRow(120.0, "deezer", 1000.0)
    assert store.tempo("demo artist\tdemo song 2") == TempoRow(None, "deezer", 1001.0)


def test_a_tempo_remembered_again_replaces_the_one_before(store):
    store.remember_tempo("demo artist\tdemo song 1", None, "deezer", 1000.0)
    store.remember_tempo("demo artist\tdemo song 1", 96.5, "tap", 2000.0)
    assert store.tempo("demo artist\tdemo song 1") == TempoRow(96.5, "tap", 2000.0)


def test_tempos_survive_reopen(tmp_path):
    path = str(tmp_path / "hub.db")
    with closing(Store(path)) as store:
        store.remember_tempo("demo artist\tdemo song 1", 120.0, "deezer", 1000.0)
    with closing(Store(path)) as store:
        assert store.tempo("demo artist\tdemo song 1") == TempoRow(120.0, "deezer", 1000.0)


def test_a_setting_is_none_until_set_then_the_last_value(store):
    assert store.setting("tempo_lookup") is None
    store.set_setting("tempo_lookup", "false")
    store.set_setting("tempo_lookup", "true")
    assert store.setting("tempo_lookup") == "true"
    assert store.setting("another") is None


def test_settings_survive_reopen(tmp_path):
    path = str(tmp_path / "hub.db")
    with closing(Store(path)) as store:
        store.set_setting("tempo_lookup", "false")
    with closing(Store(path)) as store:
        assert store.setting("tempo_lookup") == "false"
