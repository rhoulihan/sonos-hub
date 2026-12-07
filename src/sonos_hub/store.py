"""SQLite persistence: the known-speakers cache and the radio station list."""

import sqlite3
import threading
from datetime import UTC, datetime

from sonos_hub.gateway import UnknownItem
from sonos_hub.model import Station

SCHEMA_VERSION = 1  # PRAGMA user_version; a change to _SCHEMA bumps it, with a migration

_SCHEMA = """
CREATE TABLE IF NOT EXISTS speakers (
    uuid TEXT PRIMARY KEY, ip TEXT, name TEXT, model TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, logo_url TEXT
);
"""


class Store:
    """One shared connection serialised by a lock; the API calls in from a threadpool.

    Speakers are keyed by Sonos UUID, so a speaker found at a new IP updates its row.
    Updating or deleting a missing station raises UnknownItem. A database made by a newer hub
    (a higher schema version) is refused with a RuntimeError, before anything is written.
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
        self._conn.executescript(_SCHEMA)
        # Version 0 is new, or from before versions: _SCHEMA is version 1's, so it is marked.
        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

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

    def speakers(self) -> list[tuple[str, str]]:
        """(uuid, ip) for every known speaker, ordered by uuid."""
        return [(uuid, ip) for uuid, ip, _, _ in self.speaker_rows()]

    def speaker_rows(self) -> list[tuple[str, str, str, str]]:
        """(uuid, ip, name, model) for every known speaker, ordered by uuid."""
        return self._read("SELECT uuid, ip, name, model FROM speakers ORDER BY uuid")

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

    # -- internals ---------------------------------------------------------

    def _read(self, sql: str) -> list:
        with self._lock:
            return self._conn.execute(sql).fetchall()

    def _write(self, sql: str, params: tuple) -> sqlite3.Cursor:
        """Run one statement in its own transaction (committed on success, rolled back on error)."""
        with self._lock, self._conn:
            return self._conn.execute(sql, params)
