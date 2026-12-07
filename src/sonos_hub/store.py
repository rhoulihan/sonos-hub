"""SQLite persistence: the known-speakers cache, the radio station list, the Spotify sign-in, the
names stereo pairs' right speakers had before they were paired, what the hub played on Spotify,
the songs' tempos and the hub's own settings."""

import sqlite3
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sonos_hub.gateway import UnknownItem
from sonos_hub.model import RecentPlay, SpotifyItem, Station

# Each version's change, applied in turn to a database below that version. Version 0 is a new
# database, or one from before versions: version 1 creates only what isn't there, so it keeps
# what it has.
_MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS speakers (
        uuid TEXT PRIMARY KEY, ip TEXT, name TEXT, model TEXT, last_seen TEXT
    );
    CREATE TABLE IF NOT EXISTS stations (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, logo_url TEXT
    );
    """,
    """
    CREATE TABLE spotify_auth (
        id INTEGER PRIMARY KEY CHECK (id = 1), refresh_token TEXT, access_token TEXT,
        access_expires_at REAL, authorised_at REAL, display_name TEXT
    );
    CREATE TABLE spotify_pending (state TEXT PRIMARY KEY, verifier TEXT, created_at REAL);
    """,
    """
    CREATE TABLE pair_names (uuid TEXT PRIMARY KEY, name TEXT NOT NULL);
    """,
    """
    CREATE TABLE spotify_history (
        uri TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, subtitle TEXT,
        art_url TEXT, played_at REAL NOT NULL
    );
    """,
    """
    CREATE TABLE tempo_cache (key TEXT PRIMARY KEY, bpm REAL, source TEXT NOT NULL, checked_at
    REAL NOT NULL);
    CREATE TABLE hub_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
)
SCHEMA_VERSION = len(_MIGRATIONS)  # PRAGMA user_version: the number of migrations applied

PENDING_TTL_S = 600  # a sign-in begun longer ago than this can't be completed
PENDING_MAX = 10  # sign-ins in progress kept at most: a new one drops the oldest beyond this
HISTORY_MAX = 50  # Spotify plays the hub keeps for Recent: a new one drops the oldest beyond this


@dataclass(frozen=True)
class SpotifyAuthRow:
    """The Spotify sign-in: times are Unix seconds. Its repr leaves the tokens out."""

    refresh_token: str = field(repr=False)
    access_token: str = field(repr=False)
    access_expires_at: float
    authorised_at: float  # when the owner signed in: refreshing doesn't move it
    display_name: str


@dataclass(frozen=True)
class TempoRow:
    """A song's tempo as the cache has it: `bpm` None is a miss (nobody had one), `source` where
    it came from ("deezer" or "tap"), `checked_at` when (Unix seconds)."""

    bpm: float | None
    source: str
    checked_at: float


class Store:
    """One shared connection serialised by a lock; the API calls in from a threadpool.

    Speakers are keyed by Sonos UUID, so a speaker found at a new IP updates its row.
    Updating or deleting a missing station raises UnknownItem. A database made by a newer hub
    (a higher schema version) is refused with a RuntimeError, before anything is written; an
    older one is migrated, each version's change in a transaction with its version number.
    """

    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self._conn.close()
            raise RuntimeError(
                f"{path} has schema version {version}, and this hub only knows {SCHEMA_VERSION}:"
                " it was written by a newer hub. Run that one, or move the file away."
            )
        self._conn.execute("PRAGMA journal_mode=WAL")
        for number in range(version + 1, SCHEMA_VERSION + 1):
            self._migrate(number)

    def _migrate(self, number: int) -> None:
        try:
            self._conn.executescript(
                f"BEGIN; {_MIGRATIONS[number - 1]} PRAGMA user_version = {number}; COMMIT;"
            )
        except BaseException:
            if self._conn.in_transaction:
                self._conn.rollback()
            self._conn.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- speakers ----------------------------------------------------------

    def upsert_speaker(self, uuid: str, ip: str, name: str, model: str) -> None:
        self._write(
            "INSERT INTO speakers (uuid, ip, name, model, last_seen) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (uuid) DO UPDATE SET ip = excluded.ip, name = excluded.name,"
            " model = excluded.model, last_seen = excluded.last_seen",
            (uuid, ip, name, model, datetime.now(UTC).isoformat()),
        )

    def rename_speakers(self, uuids: Iterable[str], name: str) -> None:
        """Set the cached name of each known speaker of `uuids`; an unknown one is not added.
        Only the name changes: a Discover in the meantime keeps the address it wrote."""
        with self._lock, self._conn:
            self._conn.executemany(
                "UPDATE speakers SET name = ? WHERE uuid = ?", [(name, uuid) for uuid in uuids]
            )

    def speakers(self) -> list[tuple[str, str]]:
        """(uuid, ip) for every known speaker, ordered by uuid."""
        return [(uuid, ip) for uuid, ip, _, _ in self.speaker_rows()]

    def speaker_rows(self) -> list[tuple[str, str, str, str]]:
        """(uuid, ip, name, model) for every known speaker, ordered by uuid."""
        return self._read("SELECT uuid, ip, name, model FROM speakers ORDER BY uuid")

    # -- stereo pairs --------------------------------------------------------

    def remember_pair_name(self, uuid: str, name: str) -> None:
        """Keep the name speaker `uuid` had as it became a stereo pair's right speaker, in place of
        any kept for it before."""
        self._write("INSERT OR REPLACE INTO pair_names (uuid, name) VALUES (?, ?)", (uuid, name))

    def pair_names(self) -> dict[str, str]:
        """The names kept by remember_pair_name, by speaker uuid."""
        return dict(self._read("SELECT uuid, name FROM pair_names"))

    def forget_pair_name(self, uuid: str) -> None:
        """Drop the name kept for speaker `uuid`, if any."""
        self._write("DELETE FROM pair_names WHERE uuid = ?", (uuid,))

    # -- stations ----------------------------------------------------------

    def add_station(self, name: str, url: str, logo_url: str | None = None) -> Station:
        cur = self._write(
            "INSERT INTO stations (name, url, logo_url) VALUES (?, ?, ?)", (name, url, logo_url)
        )
        return Station(cur.lastrowid, name, url, logo_url)

    def stations(self) -> list[Station]:
        rows = self._read("SELECT id, name, url, logo_url FROM stations ORDER BY id")
        return [Station(*row) for row in rows]

    def update_station(self, id: int, name: str, url: str, logo_url: str | None) -> None:
        cur = self._write(
            "UPDATE stations SET name = ?, url = ?, logo_url = ? WHERE id = ?",
            (name, url, logo_url, id),
        )
        if cur.rowcount == 0:
            raise UnknownItem(id)

    def delete_station(self, id: int) -> None:
        if self._write("DELETE FROM stations WHERE id = ?", (id,)).rowcount == 0:
            raise UnknownItem(id)

    # -- the Spotify sign-in -----------------------------------------------

    def save_spotify_auth(self, auth: SpotifyAuthRow) -> None:
        """Save the sign-in, replacing any there was: there is at most one."""
        self._write(
            "INSERT OR REPLACE INTO spotify_auth (id, refresh_token, access_token,"
            " access_expires_at, authorised_at, display_name) VALUES (1, ?, ?, ?, ?, ?)",
            (
                auth.refresh_token,
                auth.access_token,
                auth.access_expires_at,
                auth.authorised_at,
                auth.display_name,
            ),
        )

    def spotify_auth(self) -> SpotifyAuthRow | None:
        rows = self._read(
            "SELECT refresh_token, access_token, access_expires_at, authorised_at, display_name"
            " FROM spotify_auth"
        )
        return SpotifyAuthRow(*rows[0]) if rows else None

    def clear_spotify_auth(self) -> None:
        self._write("DELETE FROM spotify_auth", ())

    def add_pending(self, state: str, verifier: str, now: float | None = None) -> None:
        """Keep a begun sign-in's PKCE verifier under its state, dropping any that have expired
        and all but the newest PENDING_MAX."""
        now = time.time() if now is None else now
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM spotify_pending WHERE created_at < ?", (now - PENDING_TTL_S,)
            )
            self._conn.execute(
                "INSERT INTO spotify_pending (state, verifier, created_at) VALUES (?, ?, ?)",
                (state, verifier, now),
            )
            self._conn.execute(
                "DELETE FROM spotify_pending WHERE rowid NOT IN (SELECT rowid FROM spotify_pending"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?)",
                (PENDING_MAX,),
            )

    def take_pending(self, state: str, now: float | None = None) -> str | None:
        """The verifier of the sign-in begun with `state`, which is then gone; None if there is
        none, or it was begun more than PENDING_TTL_S ago."""
        now = time.time() if now is None else now
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT verifier, created_at FROM spotify_pending WHERE state = ?", (state,)
            ).fetchone()
            self._conn.execute("DELETE FROM spotify_pending WHERE state = ?", (state,))
        if row is None or row[1] < now - PENDING_TTL_S:
            return None
        return row[0]

    def pending_states(self, now: float | None = None) -> list[str]:
        """The states of the sign-ins begun in the last PENDING_TTL_S, newest first."""
        now = time.time() if now is None else now
        rows = self._read(
            "SELECT state FROM spotify_pending WHERE created_at >= ?"
            " ORDER BY created_at DESC, rowid DESC",
            (now - PENDING_TTL_S,),
        )
        return [state for (state,) in rows]

    # -- what the hub played on Spotify ----------------------------------------

    def remember_spotify_play(self, item: SpotifyItem, played_at: float) -> None:
        """Keep that `item` was played at `played_at` (Unix seconds), in place of any earlier
        play of its URI, dropping all but the newest HISTORY_MAX plays."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO spotify_history"
                " (uri, kind, title, subtitle, art_url, played_at) VALUES (?, ?, ?, ?, ?, ?)",
                (item.uri, item.kind, item.title, item.subtitle, item.art_url, played_at),
            )
            self._conn.execute(
                "DELETE FROM spotify_history WHERE rowid NOT IN (SELECT rowid FROM spotify_history"
                " ORDER BY played_at DESC, rowid DESC LIMIT ?)",
                (HISTORY_MAX,),
            )

    def spotify_history(self) -> list[RecentPlay]:
        """The plays kept by remember_spotify_play, newest first."""
        rows = self._read(
            "SELECT played_at, uri, kind, title, subtitle, art_url FROM spotify_history"
            " ORDER BY played_at DESC, rowid DESC"
        )
        return [RecentPlay(played_at, SpotifyItem(*item)) for played_at, *item in rows]

    def forget_spotify_history(self) -> None:
        self._write("DELETE FROM spotify_history", ())

    # -- song tempos ----------------------------------------------------------

    def tempo(self, key: str) -> TempoRow | None:
        """The tempo kept for the song `key` (tempo.tempo_key), or None if none is."""
        rows = self._read("SELECT bpm, source, checked_at FROM tempo_cache WHERE key = ?", (key,))
        return TempoRow(*rows[0]) if rows else None

    def remember_tempo(self, key: str, bpm: float | None, source: str, at: float) -> None:
        """Keep the song `key`'s tempo (None: a miss) from `source`, checked at `at`, in place of
        any kept for it before."""
        self._write(
            "INSERT OR REPLACE INTO tempo_cache (key, bpm, source, checked_at) VALUES (?, ?, ?, ?)",
            (key, bpm, source, at),
        )

    # -- the hub's settings ----------------------------------------------------

    def setting(self, key: str) -> str | None:
        """The value set for `key`, or None if it was never set."""
        rows = self._read("SELECT value FROM hub_settings WHERE key = ?", (key,))
        return rows[0][0] if rows else None

    def set_setting(self, key: str, value: str) -> None:
        self._write("INSERT OR REPLACE INTO hub_settings (key, value) VALUES (?, ?)", (key, value))

    # -- internals ---------------------------------------------------------

    def _read(self, sql: str, params: tuple = ()) -> list:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def _write(self, sql: str, params: tuple) -> sqlite3.Cursor:
        """Run one statement in its own transaction (committed on success, rolled back on error)."""
        with self._lock, self._conn:
            return self._conn.execute(sql, params)
