"""Song tempo for the spectrum bars: looked up on Deezer's public API, cached in the store, or
tapped by the owner (the TAP key), and filled into each group of the state.

Deezer is asked only while the hub setting TEMPO_LOOKUP is on (the default), and only for a
song with both an artist and a title; with it off, no tempo of Deezer's is shown, but taps are
taken and shown all the same. Nothing here logs a title or an artist, or a cache key (which is
made of them), or an error that might hold them.
"""

import logging
import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import httpx

from sonos_hub.model import Group, SystemState, TempoSource, Track
from sonos_hub.store import Store

_LOG = logging.getLogger(__name__)

DEEZER_URL = "https://api.deezer.com"
SEARCH_LIMIT = 5  # results of a search looked through for our artist
TIMEOUT_S = 5
TEMPO_LOOKUP = "tempo_lookup"  # the hub setting: "false" turns lookups off
MISS_TTL_S = 30 * 86_400  # a song nobody had a tempo for is asked about again after this
BACKOFF_S = 60  # nothing is asked for this long after Deezer was unavailable
SPACING_S = 0.2  # at least this long between one lookup's end and the next one's start
SEEK_S = 3  # a position this far from where it should be is a seek: a tap's phase is lost
AGREES = 0.08  # a tapped tempo this near Deezer's (or its half or double) is taken to be it
QUEUE_MAX = 16  # songs waiting to be asked about: a new one drops the oldest beyond this
CLOSE_WAIT_S = 2  # how long close() waits for a lookup in flight

# Deezer's error codes (in a 200's {"error": {...}}) that say the query or the song is the
# trouble: asking again won't help, so they are a miss. Any other (4, its quota; 700, busy) means
# try later.
_MISS_CODES = {500, 501, 600, 800}

# A title's suffixes that name a version of the song, not another song.
_FEAT = re.compile(r"\s*\(feat\.?\s[^()]*\)\s*$", re.IGNORECASE)
_BRACKETS = re.compile(r"\s*\[[^\[\]]*\]\s*$")
_DASH = " - "

type TempoLookup = Callable[[str, str], float | None]  # (artist, title) -> bpm; None: a miss


class TempoUnavailable(Exception):
    """Deezer can't say now (a rate limit, a failure, no connection, a reply that can't be read):
    nothing is cached, and it is asked again later. The message never holds the song."""


class NoTrack(Exception):
    """A tap for a group whose track has no URI (or that the hub hasn't read)."""


def _collapse(text: str | None) -> str:
    return " ".join((text or "").split())


def base_title(title: str) -> str:
    """`title` with its whitespace collapsed and the suffixes that name a version dropped, last
    first: " - …Remaster…", " - … Version", "(feat. …)" and "[…]". A title that is all suffix is
    kept as it is."""
    base = _collapse(title)
    while True:
        head, dash, tail = base.rpartition(_DASH)
        tail = tail.casefold()
        if dash and head.strip() and ("remaster" in tail or tail.endswith("version")):
            shorter = head
        else:
            shorter = _BRACKETS.sub("", _FEAT.sub("", base))
        shorter = shorter.strip()
        if not shorter or shorter == base:
            return base
        base = shorter


def tempo_key(artist: str | None, title: str | None) -> str | None:
    """The tempo cache's key for a song: its artist and base title (base_title), case folded,
    with whitespace collapsed. None when either is blank."""
    artist, title = _collapse(artist), _collapse(title)
    if not artist or not title:
        return None
    return f"{artist.casefold()}\t{base_title(title).casefold()}"  # no tab is left in either


def tempo_lookup_on(store: Store) -> bool:
    """Whether the hub setting TEMPO_LOOKUP is on: it is unless set "false"."""
    return store.setting(TEMPO_LOOKUP) != "false"


def http_client() -> httpx.Client:
    """The client for Deezer in production."""
    return httpx.Client(timeout=TIMEOUT_S, follow_redirects=False)


class DeezerTempo:
    """A song's tempo from Deezer's public API, which needs no key: its search, then the track's
    `bpm`.

    The search is for "<artist> <base title>"; the first of its results whose artist's name
    contains ours, or is contained in it (case folded), is the song. No such result, a bpm that
    isn't a number above 0, a 404, or a Deezer error about the query or the song, is a miss
    (None). A 429, a 5xx or any other refusal, no connection, a reply that can't be read, or
    Deezer's quota or busy error raises TempoUnavailable.
    """

    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def lookup(self, artist: str, title: str) -> float | None:
        ours = _collapse(artist).casefold()
        found = self._get(
            "/search",
            {"q": f"{_collapse(artist)} {base_title(title)}", "limit": str(SEARCH_LIMIT)},
        )
        if found is None:
            return None
        results = found.get("data")
        if not isinstance(results, list):
            raise TempoUnavailable("Deezer's search reply couldn't be read")
        track_id = next((r["id"] for r in results if _by(r, ours)), None)
        if track_id is None:
            return None
        track = self._get(f"/track/{track_id}")
        bpm = None if track is None else track.get("bpm")
        if isinstance(bpm, bool) or not isinstance(bpm, (int, float)):
            return None
        return float(bpm) if math.isfinite(bpm) and bpm > 0 else None

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any] | None:
        """Deezer's reply to GET `path`, as an object; None for a miss (see the class)."""
        try:
            response = self._http.get(DEEZER_URL + path, params=params)
        except httpx.HTTPError as e:
            raise TempoUnavailable(f"no connection to Deezer ({type(e).__name__})") from e
        if response.status_code == 404:
            return None
        if response.status_code == 429:
            raise TempoUnavailable("Deezer is rate limiting (429)")
        if response.status_code != 200:
            raise TempoUnavailable(f"Deezer refused or failed ({response.status_code})")
        try:
            body = response.json()
        except ValueError as e:  # not JSON, or not text
            raise TempoUnavailable("Deezer's reply couldn't be read") from e
        if not isinstance(body, dict):
            raise TempoUnavailable("Deezer's reply couldn't be read")
        if "error" in body:
            error = body["error"]
            code = error.get("code") if isinstance(error, dict) else None
            if code in _MISS_CODES:
                return None
            told = code if isinstance(code, int) else "unknown"  # nothing else of Deezer's
            raise TempoUnavailable(f"Deezer can't answer now (error {told})")
        return body


def _by(result: object, ours: str) -> bool:
    """Whether a search result is a track whose artist's name contains `ours`, or is in it."""
    if not isinstance(result, dict):
        return False
    track_id, artist = result.get("id"), result.get("artist")
    if isinstance(track_id, bool) or not isinstance(track_id, int) or not isinstance(artist, dict):
        return False
    name = artist.get("name")
    theirs = _collapse(name).casefold() if isinstance(name, str) else ""
    return bool(theirs) and (theirs in ours or ours in theirs)


class FakeTempo:
    """FAKE mode's lookup, with no network: 120 bpm for every placeholder song but MISS, which
    nobody has a tempo for."""

    MISS = ("Demo Artist", "Demo Song 3")

    def lookup(self, artist: str, title: str) -> float | None:
        return None if tempo_key(artist, title) == tempo_key(*self.MISS) else 120.0


@dataclass(frozen=True)
class _Tap:
    """A tap on TAP: the track it was tapped on (uri, title, artist), the tempo it set (the tapped
    one, or Deezer's that it agreed with) and that tempo's source, and when a beat fell by the
    hub's clock (Unix seconds); None once that beat is lost (a pause or a seek)."""

    track: tuple[str | None, str | None, str | None]
    bpm: float
    source: TempoSource
    beat_epoch: float | None


def _identity(track: Track) -> tuple[str | None, str | None, str | None]:
    """What a tap holds for: one track. A stream keeps its URI from song to song, so its title
    and artist count too."""
    return track.uri, track.title, track.artist


def _agrees(tapped: float, deezer: float) -> bool:
    """Whether a tapped tempo is within AGREES of Deezer's, of its half or of its double: taps
    count a song's beats at whichever of those the hand finds."""
    return any(abs(tapped - bpm) <= AGREES * bpm for bpm in (deezer, deezer / 2, deezer * 2))


def _beat_phase(tap: _Tap, group: Group) -> float | None:
    """Where the tap's beat falls in the group's track by this reading, folded by the tap's beat
    (60 / bpm): the track's position at the beat's time, as the reading runs it on from
    position_s at position_at. A screen runs its position on from the same reading, so whatever
    the reading's rounding, the beat lands where it was tapped. None with no beat or position."""
    if tap.beat_epoch is None or group.position_s is None or group.position_at is None:
        return None
    return (group.position_s + (tap.beat_epoch - group.position_at)) % (60 / tap.bpm)


def _seeked(before: Group | None, after: Group) -> bool:
    """Whether the group's position jumped between two readings, more than SEEK_S from where it
    could have run to. Running only while it played: from `before`'s position plus the time
    between them if it played throughout, anywhere from no time to all of it if it played in
    one. Unknown positions are no seek."""
    if before is None:
        return False
    was, was_at = before.position_s, before.position_at
    now, now_at = after.position_s, after.position_at
    if was is None or was_at is None or now is None or now_at is None:
        return False
    playing = (before.transport == "PLAYING", after.transport == "PLAYING")
    elapsed = max(0.0, now_at - was_at)
    low = high = float(was)
    if any(playing):
        high += elapsed
    if all(playing):
        low = high
    return not low - SEEK_S <= now <= high + SEEK_S


class TempoService:
    """Fills each group's bpm, beat_phase_s and tempo_source (annotate), from a tap, the cache or
    a lookup in the background, and takes the TAP key's taps (tap).

    `lookup` is DeezerTempo's (or FakeTempo's); `enabled()` says whether the hub setting is on;
    `notify()` (the StateHub's) is called once a lookup has found a tempo, so the next reading
    shows it; `clock()` is the wall clock (Unix seconds).

    Lookups run one at a time on a worker thread of their own, started with the first: at least
    SPACING_S apart, and none for BACKOFF_S after TempoUnavailable. A song found, or a miss, is
    cached; a miss is asked about again after MISS_TTL_S.
    """

    def __init__(
        self,
        store: Store,
        lookup: TempoLookup,
        enabled: Callable[[], bool],
        notify: Callable[[], None],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._lookup = lookup
        self._enabled = enabled
        self._notify = notify
        self._clock = clock
        self._lock = threading.Condition()
        self._tracks: dict[str, Track] = {}  # each group's track at the last reading, by coord
        self._taps: dict[str, _Tap] = {}  # by coordinator
        self._queued: dict[str, tuple[str, str]] = {}  # key -> (artist, title), oldest first
        self._asking: str | None = None  # the key being looked up
        self._backoff_until = 0.0
        self._last_done: float | None = None  # when the last lookup ended, by the clock
        self._worker: threading.Thread | None = None
        self._stopped = False

    # -- the state ---------------------------------------------------------

    def annotate(self, state: SystemState, prev: SystemState, now: float) -> SystemState:
        """`state` with each group's tempo filled in; `prev` is the reading before it, `now` the
        time (by the clock).

        A tap for the group's coordinator wins while its track plays on: its tempo, and its beat
        as a phase in this reading's position (_beat_phase). A pause or a seek loses the beat for
        good, the tempo holding for the track; another track drops the tap. Then the cached tempo
        of the song, with no phase; then none, and the song is queued to be asked about (unless
        it is a miss checked in the last MISS_TTL_S). With the setting off, only tapped tempos
        show (a tap's that kept Deezer's doesn't), and nothing is asked.
        """
        before = {g.coordinator_uuid: g for g in prev.groups}
        with self._lock:
            self._tracks = {g.coordinator_uuid: g.track for g in state.groups}
            for group in state.groups:
                coord = group.coordinator_uuid
                tap = self._taps.get(coord)
                if tap is None:
                    continue
                if _identity(group.track) != tap.track:
                    del self._taps[coord]
                elif group.transport in ("PAUSED_PLAYBACK", "STOPPED") or _seeked(
                    before.get(coord), group
                ):
                    self._taps[coord] = replace(tap, beat_epoch=None)
            for coord in self._taps.keys() - self._tracks.keys():  # no group of its own now
                del self._taps[coord]
            taps = dict(self._taps)
        on = self._enabled()
        groups = tuple(self._tempo(g, taps.get(g.coordinator_uuid), on, now) for g in state.groups)
        return replace(state, groups=groups)

    def _tempo(self, group: Group, tap: _Tap | None, on: bool, now: float) -> Group:
        none = replace(group, bpm=None, beat_phase_s=None, tempo_source=None)
        if tap is not None and (on or tap.source == "tap"):
            phase = _beat_phase(tap, group)
            return replace(group, bpm=tap.bpm, beat_phase_s=phase, tempo_source=tap.source)
        track = group.track
        key = tempo_key(track.artist, track.title)
        if key is None or track.artist is None or track.title is None:  # (both, when a key)
            return none
        row = self._store.tempo(key)
        if row is not None and row.bpm is not None and (on or row.source == "tap"):
            source: Any = row.source  # "deezer" or "tap": all the cache is given
            return replace(group, bpm=row.bpm, beat_phase_s=None, tempo_source=source)
        if on and (row is None or now - row.checked_at >= MISS_TTL_S):
            self._ask(key, track.artist, track.title, now)
        return none

    # -- taps --------------------------------------------------------------

    def tap(self, coord: str, bpm: float, beat_epoch: float) -> None:
        """The TAP key's tempo for the group `coord` leads, with a beat at `beat_epoch` by the
        hub's clock (Unix seconds). The beat holds while the group's track plays on (annotate).

        A tempo of Deezer's cached for the song (with the setting on) that the tapped one agrees
        with (_agrees) stays the song's: the tap only locks the beat. Otherwise the tapped tempo
        is the song's, and the cache keeps it (source "tap"). NoTrack if the group's track has no
        URI, or the hub hasn't read the group."""
        with self._lock:
            track = self._tracks.get(coord)
            if track is None or not track.uri:
                raise NoTrack(coord)
            key = tempo_key(track.artist, track.title)
            row = self._store.tempo(key) if key is not None and self._enabled() else None
            deezer = row.bpm if row is not None and row.source == "deezer" else None
            if deezer is not None and _agrees(bpm, deezer):
                self._taps[coord] = _Tap(_identity(track), deezer, "deezer", beat_epoch)
                return
            self._taps[coord] = _Tap(_identity(track), bpm, "tap", beat_epoch)
            if key is not None:
                self._store.remember_tempo(key, bpm, "tap", self._clock())

    # -- lookups -----------------------------------------------------------

    def _ask(self, key: str, artist: str, title: str, now: float) -> None:
        """Queue the song `key` to be looked up, unless it is already, the service has closed, or
        lookups are backing off."""
        with self._lock:
            if self._stopped or now < self._backoff_until:
                return
            if key in self._queued or key == self._asking:
                return
            self._queued[key] = (artist, title)
            while len(self._queued) > QUEUE_MAX:
                del self._queued[next(iter(self._queued))]
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, name="tempo", daemon=True)
                self._worker.start()
            self._lock.notify_all()

    def _work(self) -> None:
        while True:
            with self._lock:
                self._lock.wait_for(lambda: self._queued or self._stopped)
                if self._stopped:
                    return
                key = next(iter(self._queued))
                artist, title = self._queued.pop(key)
                self._asking = key
                if self._last_done is not None:
                    wait = self._last_done + SPACING_S - self._clock()
                    if wait > 0:  # at most SPACING_S, should the clock go back
                        self._lock.wait_for(lambda: self._stopped, min(wait, SPACING_S))
                if self._stopped:
                    return
            try:
                self._look_up(key, artist, title)
            finally:
                with self._lock:
                    self._asking = None
                    self._last_done = self._clock()
                    self._lock.notify_all()

    def _look_up(self, key: str, artist: str, title: str) -> None:
        """Ask about one song, if lookups are still on and the cache still has no answer for it,
        and keep the answer: never in place of a tapped tempo."""
        try:
            if not self._enabled() or not self._wanted(self._store.tempo(key)):
                return
            bpm = self._lookup(artist, title)
        except TempoUnavailable as e:
            self._back_off(str(e))
            return
        except Exception as e:  # noqa: BLE001 -- the worker goes on; its message may hold the song
            self._back_off(f"the lookup failed ({type(e).__name__})")
            return
        try:
            with self._lock:
                if not self._wanted(self._store.tempo(key)):
                    return
                self._store.remember_tempo(key, bpm, "deezer", self._clock())
        except Exception as e:  # noqa: BLE001
            _LOG.warning("couldn't cache a song's tempo: %s", type(e).__name__)
            return
        _LOG.debug("song tempo looked up: %s", "found" if bpm is not None else "a miss")
        if bpm is not None:
            try:
                self._notify()
            except Exception as e:  # noqa: BLE001 -- the next reading shows it all the same
                _LOG.warning("couldn't tell the hub of a song's tempo: %s", type(e).__name__)

    def _wanted(self, row: Any) -> bool:
        """Whether a song whose cache row is `row` is to be asked about now."""
        return row is None or (row.bpm is None and self._clock() - row.checked_at >= MISS_TTL_S)

    def _back_off(self, why: str) -> None:
        with self._lock:
            self._backoff_until = self._clock() + BACKOFF_S
            self._queued.clear()  # asked for again by the readings after the back-off
        _LOG.warning("song tempo unavailable, none asked for %d s: %s", BACKOFF_S, why)

    def wait_idle(self, timeout: float = 5) -> bool:
        """Wait until no lookup is queued or being made; whether that came within `timeout`."""
        with self._lock:
            return self._lock.wait_for(
                lambda: self._stopped or (not self._queued and self._asking is None), timeout
            )

    def close(self) -> None:
        """Stop the worker: queued lookups are dropped, and one in flight is waited for up to
        CLOSE_WAIT_S."""
        with self._lock:
            self._stopped = True
            self._queued.clear()
            self._lock.notify_all()
            worker = self._worker
        if worker is not None and worker is not threading.current_thread():
            worker.join(CLOSE_WAIT_S)
