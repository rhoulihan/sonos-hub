"""Song tempo: the cache key, the Deezer lookup (through httpx.MockTransport: no network), FAKE
mode's lookup, and the TempoService that fills each group's bpm, beat phase and source."""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import replace

import httpx
import pytest

from sonos_hub.model import Group, Room, SystemState, Track
from sonos_hub.store import TempoRow
from sonos_hub.tempo import (
    BACKOFF_S,
    MISS_TTL_S,
    SPACING_S,
    TEMPO_LOOKUP,
    DeezerTempo,
    FakeTempo,
    NoTrack,
    TempoService,
    TempoUnavailable,
    tempo_key,
    tempo_lookup_on,
)

# -- the cache key -------------------------------------------------------------------------------


def test_a_remaster_and_spacing_and_case_make_no_other_song():
    key = tempo_key("Dave Brubeck", "Take Five - 2003 Remaster")
    assert key is not None
    assert key == tempo_key("dave  brubeck", "Take Five")


@pytest.mark.parametrize(
    "title",
    [
        "Demo Song (feat. Example Band)",
        "Demo Song (Feat. Example Band)",
        "Demo Song [Live at the Example Hall]",
        "Demo Song - Single Version",
        "Demo Song - Remastered 2011",
        "Demo Song - 2011 Remaster",
        "Demo Song (feat. Example Band) - 2011 Remaster",
        "Demo Song [Bonus Track] (feat. Example Band)",
        "  Demo\tSong  ",
    ],
)
def test_a_title_suffix_is_dropped(title):
    assert tempo_key("Demo Artist", title) == tempo_key("Demo Artist", "Demo Song")


@pytest.mark.parametrize("title", ["Demo Song - Live", "Demo Song (Live)", "Demo Song, Part 2"])
def test_any_other_title_is_another_song(title):
    assert tempo_key("Demo Artist", title) != tempo_key("Demo Artist", "Demo Song")


def test_a_title_that_is_all_suffix_is_kept_as_it_is():
    assert tempo_key("Demo Artist", "[Untitled]") is not None
    assert tempo_key("Demo Artist", "[Untitled]") != tempo_key("Demo Artist", "[Another]")


def test_the_artist_and_title_cannot_run_into_each_other():
    assert tempo_key("Demo Artist", "Song") != tempo_key("Demo", "Artist Song")


@pytest.mark.parametrize(
    ("artist", "title"),
    [
        (None, "Demo Song"),
        ("", "Demo Song"),
        ("  ", "Demo Song"),
        ("Demo Artist", None),
        ("Demo Artist", ""),
        ("Demo Artist", " \t"),
    ],
)
def test_a_blank_artist_or_title_has_no_key(artist, title):
    assert tempo_key(artist, title) is None


# -- the Deezer lookup ---------------------------------------------------------------------------

TAKE_FIVE = 1031007


def _no_data() -> httpx.Response:
    return httpx.Response(
        200, json={"error": {"type": "DataException", "message": "no data", "code": 800}}
    )


class Deezer:
    """The far end of the Deezer client: every request kept. /search answers `results`,
    /track/{id} the track of `tracks` (else Deezer's "no data"); a path in `replies` is answered
    by its reply instead."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.results: list[object] = [
            {"id": TAKE_FIVE, "title": "Take Five", "artist": {"name": "The Dave Brubeck Quartet"}}
        ]
        self.tracks: dict[int, dict[str, object]] = {TAKE_FIVE: {"id": TAKE_FIVE, "bpm": 172.3}}
        self.replies: dict[str, Callable[[httpx.Request], httpx.Response]] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path in self.replies:
            return self.replies[path](request)
        if path == "/search":
            return httpx.Response(200, json={"data": self.results, "total": len(self.results)})
        track = self.tracks.get(int(path.removeprefix("/track/")))
        return _no_data() if track is None else httpx.Response(200, json=track)

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]


@pytest.fixture
def deezer() -> Deezer:
    return Deezer()


@pytest.fixture
def lookup(deezer) -> DeezerTempo:
    return DeezerTempo(httpx.Client(transport=httpx.MockTransport(deezer)))


def _result(id: int, artist: str) -> dict[str, object]:
    return {"id": id, "title": "Demo Song", "artist": {"name": artist}}


def test_a_song_is_searched_by_artist_and_base_title_then_its_track_read(lookup, deezer):
    assert lookup.lookup("Dave Brubeck", "Take Five - 2003 Remaster") == 172.3
    search, track = deezer.requests
    assert (search.method, search.url.host, search.url.path) == ("GET", "api.deezer.com", "/search")
    assert dict(search.url.params) == {"q": "Dave Brubeck Take Five", "limit": "5"}
    assert (track.method, str(track.url)) == ("GET", f"https://api.deezer.com/track/{TAKE_FIVE}")


def test_the_first_result_by_our_artist_is_taken(lookup, deezer):
    deezer.results = [
        _result(1, "Another Artist"),
        _result(2, "Demo Artist & Example Band"),  # contains ours
        _result(3, "Demo Artist"),
    ]
    deezer.tracks = {2: {"id": 2, "bpm": 98.0}, 3: {"id": 3, "bpm": 140.0}}
    assert lookup.lookup("Demo Artist", "Demo Song") == 98.0
    assert deezer.paths() == ["/search", "/track/2"]


def test_a_result_whose_artist_is_contained_in_ours_is_taken(lookup, deezer):
    deezer.results = [_result(7, "DEMO ARTIST")]
    deezer.tracks = {7: {"id": 7, "bpm": 121}}
    assert lookup.lookup("Demo  Artist, Example Band", "Demo Song") == 121.0


@pytest.mark.parametrize(
    "results",
    [
        [],
        [_result(1, "Another Artist")],
        [_result(1, "")],  # an empty name is in every name: it matches nothing
        [
            {"id": 1, "title": "Demo Song"},
            "nonsense",
            {"id": "1", "artist": {"name": "Demo Artist"}},
        ],
    ],
)
def test_no_result_by_our_artist_is_a_miss(lookup, deezer, results):
    deezer.results = results
    assert lookup.lookup("Demo Artist", "Demo Song") is None
    assert deezer.paths() == ["/search"]


@pytest.mark.parametrize("bpm", [0, 0.0, -5, None, "120", True, "missing"])
def test_a_track_without_a_positive_bpm_is_a_miss(lookup, deezer, bpm):
    deezer.results = [_result(4, "Demo Artist")]
    deezer.tracks = {4: {"id": 4} if bpm == "missing" else {"id": 4, "bpm": bpm}}
    assert lookup.lookup("Demo Artist", "Demo Song") is None


def test_a_track_deezer_has_no_data_for_is_a_miss(lookup, deezer):
    deezer.results = [_result(4, "Demo Artist")]
    deezer.tracks = {}
    assert lookup.lookup("Demo Artist", "Demo Song") is None


def test_a_bpm_that_is_no_finite_number_is_a_miss(lookup, deezer):
    deezer.results = [_result(4, "Demo Artist")]
    deezer.replies["/track/4"] = lambda request: httpx.Response(
        200, content=b'{"id": 4, "bpm": Infinity}'
    )
    assert lookup.lookup("Demo Artist", "Demo Song") is None


@pytest.mark.parametrize("code", [500, 501, 600, 800])
@pytest.mark.parametrize("path", ["/search", "/track/4"])
def test_a_deezer_error_about_the_query_or_the_song_is_a_miss(lookup, deezer, code, path):
    deezer.results = [_result(4, "Demo Artist")]
    deezer.replies[path] = lambda request: httpx.Response(
        200, json={"error": {"type": "Exception", "message": "placeholder", "code": code}}
    )
    assert lookup.lookup("Demo Artist", "Demo Song") is None


def test_a_track_that_is_a_404_is_a_miss(lookup, deezer):
    deezer.results = [_result(4, "Demo Artist")]
    deezer.replies["/track/4"] = lambda request: httpx.Response(404)
    assert lookup.lookup("Demo Artist", "Demo Song") is None


def _connection_refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("[Errno 111] Connection refused", request=request)


def _timed_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


UNAVAILABLE: list[Callable[[httpx.Request], httpx.Response]] = [
    lambda request: httpx.Response(429),
    lambda request: httpx.Response(503),
    lambda request: httpx.Response(500),
    lambda request: httpx.Response(403),
    _connection_refused,
    _timed_out,
    lambda request: httpx.Response(200, content=b"<html>not json</html>"),
    lambda request: httpx.Response(200, content=b"\xff\xfe\xfa"),
    lambda request: httpx.Response(200, json=["not", "an", "object"]),
    lambda request: httpx.Response(  # Deezer's quota: about 50 requests in 5 s
        200, json={"error": {"type": "Exception", "message": "Quota limit exceeded", "code": 4}}
    ),
    lambda request: httpx.Response(
        200, json={"error": {"type": "Exception", "message": "Service busy", "code": 700}}
    ),
    lambda request: httpx.Response(200, json={"error": "unexpected"}),
]


@pytest.mark.parametrize("reply", UNAVAILABLE)
@pytest.mark.parametrize("path", ["/search", "/track/4"])
def test_a_rate_limit_failure_or_unreadable_reply_is_tempo_unavailable(lookup, deezer, reply, path):
    deezer.results = [_result(4, "Demo Artist")]
    deezer.tracks = {4: {"id": 4, "bpm": 120}}
    deezer.replies[path] = reply
    with pytest.raises(TempoUnavailable) as exc:
        lookup.lookup("Demo Artist", "Demo Song")
    assert deezer.paths()[-1] == path
    for told in (str(exc.value), repr(exc.value)):
        assert "Demo" not in told and "demo" not in told


def test_a_search_reply_without_its_data_is_tempo_unavailable(lookup, deezer):
    deezer.replies["/search"] = lambda request: httpx.Response(200, json={"total": 0})
    with pytest.raises(TempoUnavailable):
        lookup.lookup("Demo Artist", "Demo Song")


# -- FAKE mode's lookup --------------------------------------------------------------------------


def test_fake_tempo_has_120_bpm_for_the_placeholder_songs_but_one():
    fake = FakeTempo()
    assert fake.lookup("Demo Artist", "Demo Song 1") == 120.0
    assert fake.lookup("Example Band", "Demo Song 2") == 120.0
    assert fake.lookup(*FakeTempo.MISS) is None


# -- the service ---------------------------------------------------------------------------------

LIVING = "RINCON_000E58A1B2C301400"
PATIO = "RINCON_000E58A1B2C601400"
T0 = 1_800_000_000.0
DAY = 86_400
SONG = Track(
    title="Demo Song 1",
    artist="Demo Artist",
    album="Demo Album",
    uri="x-sonos-spotify:spotify%3atrack%3ademotrack0000000000001?sid=12&flags=8224&sn=1",
)
OTHER_SONG = Track(
    title="Demo Song 2",
    artist="Example Band",
    uri="x-sonos-spotify:spotify%3atrack%3ademotrack0000000000002?sid=12&flags=8224&sn=1",
)
KEY = tempo_key("Demo Artist", "Demo Song 1")


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> float:
        return self.now


class Lookups:
    """The lookup the service is given: each call kept, each answered by `answer`. With `hold`
    set, a call waits for `release` first (and `started` says one has begun)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.answer: Callable[[str, str], float | None] = lambda artist, title: 172.3
        self.hold = False
        self.started, self.release = threading.Event(), threading.Event()

    def __call__(self, artist: str, title: str) -> float | None:
        self.calls.append((artist, title))
        self.started.set()
        if self.hold:
            assert self.release.wait(5), "the test never released the lookup"
        return self.answer(artist, title)


class Notified:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> None:
        self.count += 1


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def lookups() -> Lookups:
    return Lookups()


@pytest.fixture
def notified() -> Notified:
    return Notified()


@pytest.fixture
def service(store, lookups, notified, clock):
    s = TempoService(store, lookups, lambda: tempo_lookup_on(store), notified, clock)
    yield s
    s.close()


def _group(
    coord: str = LIVING,
    track: Track = SONG,
    position_s: int | None = 30,
    position_at: float | None = T0,
    transport: str = "PLAYING",
) -> Group:
    return Group(
        coordinator_uuid=coord,
        room_uuids=(coord,),
        transport=transport,  # type: ignore[arg-type]
        track=track,
        group_volume=20,
        position_s=position_s,
        position_at=position_at,
        duration_s=215,
    )


def _state(*groups: Group) -> SystemState:
    rooms = {g.coordinator_uuid: _room(g.coordinator_uuid) for g in groups}
    return SystemState(rooms=rooms, groups=groups)


def _room(uuid: str) -> Room:
    return Room(uuid, "Den", "Play:3", "192.168.1.22", 20, False, True, (uuid,))


EMPTY = SystemState(rooms={}, groups=())


def _tempo(state: SystemState, coord: str = LIVING) -> tuple[object, object, object]:
    group = next(g for g in state.groups if g.coordinator_uuid == coord)
    return group.bpm, group.beat_phase_s, group.tempo_source


def _read(service: TempoService, clock: Clock, *groups: Group, prev=EMPTY) -> SystemState:
    """annotate a reading of `groups` made now, by the clock."""
    return service.annotate(_state(*groups), prev, clock.now)


def test_a_song_found_is_cached_shown_with_its_source_and_the_hub_told(
    service, store, lookups, notified, clock
):
    first = _read(service, clock, _group())
    assert _tempo(first) == (None, None, None)  # asked in the background
    assert service.wait_idle()
    assert lookups.calls == [("Demo Artist", "Demo Song 1")]
    assert store.tempo(KEY) == TempoRow(172.3, "deezer", T0)
    assert notified.count == 1
    assert _tempo(_read(service, clock, _group(), prev=first)) == (172.3, None, "deezer")
    assert service.wait_idle() and len(lookups.calls) == 1


def test_annotate_changes_nothing_else(service, store, clock):
    store.remember_tempo(KEY, 172.3, "deezer", T0)
    reading = _state(_group(), _group(PATIO, OTHER_SONG))
    annotated = service.annotate(reading, EMPTY, clock.now)
    assert annotated.rooms == reading.rooms
    assert [replace(g, bpm=None, tempo_source=None) for g in annotated.groups] == list(
        reading.groups
    )


def test_a_miss_is_cached_and_not_asked_again_within_30_days(
    service, store, lookups, notified, clock
):
    lookups.answer = lambda artist, title: None
    _read(service, clock, _group())
    assert service.wait_idle()
    assert store.tempo(KEY) == TempoRow(None, "deezer", T0)
    assert notified.count == 0  # nothing to show
    clock.now = T0 + MISS_TTL_S - 1
    assert _tempo(_read(service, clock, _group())) == (None, None, None)
    assert service.wait_idle() and len(lookups.calls) == 1


def test_a_miss_is_asked_again_after_30_days(service, store, lookups, clock):
    assert MISS_TTL_S == 30 * DAY
    store.remember_tempo(KEY, None, "deezer", T0)
    clock.now = T0 + MISS_TTL_S
    _read(service, clock, _group())
    assert service.wait_idle()
    assert lookups.calls == [("Demo Artist", "Demo Song 1")]
    assert store.tempo(KEY) == TempoRow(172.3, "deezer", T0 + MISS_TTL_S)


def test_a_tempo_found_is_never_asked_again(service, store, lookups, clock):
    store.remember_tempo(KEY, 172.3, "deezer", T0)
    clock.now = T0 + 400 * DAY
    assert _tempo(_read(service, clock, _group())) == (172.3, None, "deezer")
    assert service.wait_idle() and lookups.calls == []


def test_after_tempo_unavailable_nothing_is_cached_or_asked_for_60_s(
    service, store, lookups, clock, caplog
):
    def unavailable(artist: str, title: str) -> float | None:
        raise TempoUnavailable("Deezer is rate limiting (429)")

    lookups.answer = unavailable
    _read(service, clock, _group())
    assert service.wait_idle()
    assert store.tempo(KEY) is None
    assert "429" in caplog.text
    assert BACKOFF_S == 60
    clock.now = T0 + BACKOFF_S - 1
    _read(service, clock, _group(), _group(PATIO, OTHER_SONG))
    assert service.wait_idle() and len(lookups.calls) == 1
    lookups.answer = lambda artist, title: 172.3
    clock.now = T0 + BACKOFF_S
    _read(service, clock, _group())
    assert service.wait_idle() and len(lookups.calls) == 2
    assert store.tempo(KEY) == TempoRow(172.3, "deezer", T0 + BACKOFF_S)


def test_the_songs_queued_behind_an_unavailable_one_wait_out_the_back_off(
    service, store, lookups, clock
):
    def unavailable(artist: str, title: str) -> float | None:
        raise TempoUnavailable("Deezer failed (503)")

    lookups.answer, lookups.hold = unavailable, True
    _read(service, clock, _group(), _group(PATIO, OTHER_SONG))  # both queued, the first held
    assert lookups.started.wait(5)
    lookups.release.set()
    assert service.wait_idle()
    assert lookups.calls == [("Demo Artist", "Demo Song 1")]
    assert store.tempo(tempo_key("Example Band", "Demo Song 2")) is None


def test_a_lookup_that_fails_some_other_way_backs_off_and_the_worker_goes_on(
    service, store, lookups, clock, caplog
):
    def broken(artist: str, title: str) -> float | None:
        raise KeyError(title)  # its message would hold the title

    lookups.answer = broken
    _read(service, clock, _group())
    assert service.wait_idle()
    assert "KeyError" in caplog.text and "Demo Song" not in caplog.text
    lookups.answer = lambda artist, title: 172.3
    clock.now = T0 + BACKOFF_S
    _read(service, clock, _group())
    assert service.wait_idle()
    assert store.tempo(KEY) == TempoRow(172.3, "deezer", T0 + BACKOFF_S)


def test_nothing_is_asked_or_shown_while_the_setting_is_off(service, store, lookups, clock):
    assert TEMPO_LOOKUP == "tempo_lookup"
    store.set_setting(TEMPO_LOOKUP, "false")
    store.remember_tempo(tempo_key("Example Band", "Demo Song 2"), 96.0, "deezer", T0)
    reading = _read(service, clock, _group(), _group(PATIO, OTHER_SONG))
    assert service.wait_idle() and lookups.calls == []
    assert _tempo(reading) == _tempo(reading, PATIO) == (None, None, None)


def test_the_setting_is_on_unless_set_off(store):
    assert tempo_lookup_on(store)
    store.set_setting(TEMPO_LOOKUP, "false")
    assert not tempo_lookup_on(store)
    store.set_setting(TEMPO_LOOKUP, "true")
    assert tempo_lookup_on(store)


def test_a_lookup_queued_before_the_setting_went_off_is_not_made(service, store, lookups, clock):
    lookups.hold = True
    _read(service, clock, _group(), _group(PATIO, OTHER_SONG))
    assert lookups.started.wait(5)
    store.set_setting(TEMPO_LOOKUP, "false")
    lookups.release.set()
    assert service.wait_idle()
    assert lookups.calls == [("Demo Artist", "Demo Song 1")]


@pytest.mark.parametrize(
    "track",
    [
        Track(),  # line-in, TV audio
        Track(title="Example Radio", uri="x-rincon-mp3radio://radio.example.com/live"),
        Track(artist="Demo Artist"),
        Track(title="  ", artist="Demo Artist"),
    ],
)
def test_a_group_with_no_artist_or_no_title_asks_nothing(service, lookups, clock, track):
    """Review Focus 1: line-in, TV audio, radio between songs."""
    reading = _read(service, clock, _group(track=track))
    assert service.wait_idle() and lookups.calls == []
    assert _tempo(reading) == (None, None, None)


def test_a_song_is_asked_once_however_often_it_is_read(service, lookups, clock):
    lookups.hold = True
    reading = _read(service, clock, _group())
    assert lookups.started.wait(5)
    for _ in range(5):
        reading = _read(service, clock, _group(), _group(PATIO, SONG), prev=reading)
    lookups.release.set()
    assert service.wait_idle()
    assert lookups.calls == [("Demo Artist", "Demo Song 1")]


def test_annotate_never_waits_for_a_lookup(service, lookups, clock):
    lookups.hold = True
    started = time.monotonic()
    _read(service, clock, _group())
    assert lookups.started.wait(5)
    _read(service, clock, _group(PATIO, OTHER_SONG))
    assert time.monotonic() - started < 1
    lookups.release.set()
    assert service.wait_idle()


def test_lookups_are_at_least_0_2_s_apart(store, lookups, notified):
    assert SPACING_S == 0.2
    times: list[tuple[float, float]] = []

    def timed(artist: str, title: str) -> float | None:
        times.append((time.monotonic(), time.monotonic()))
        return 120.0

    lookups.answer = timed
    service = TempoService(store, lookups, lambda: True, notified, time.time)
    try:
        service.annotate(_state(_group(), _group(PATIO, OTHER_SONG)), EMPTY, time.time())
        assert service.wait_idle()
    finally:
        service.close()
    (_, first_done), (second_start, _) = times
    assert second_start - first_done >= SPACING_S - 0.005  # the timers' own granularity


def test_close_stops_the_worker_and_nothing_is_asked_after(service, lookups, clock):
    service.close()
    _read(service, clock, _group())
    assert service.wait_idle() and lookups.calls == []
    service.close()  # twice is harmless


# -- taps ----------------------------------------------------------------------------------------

# A beat tapped on TAP, by the hub's clock: 1.7 s after the first reading of _group(), so 31.7 s
# into its track (a beat at 0.2 s past each half second, at 120 bpm).
BEAT = T0 + 1.7


def _locked_to(state: SystemState, beat_epoch: float, coord: str = LIVING) -> bool:
    """Whether the group's beat, as a screen works it out from the reading (its phase, less its
    position, at the time of the reading), falls on `beat_epoch` by the hub's clock, to the
    millisecond."""
    group = next(g for g in state.groups if g.coordinator_uuid == coord)
    assert None not in (group.bpm, group.beat_phase_s, group.position_s, group.position_at)
    period = 60 / group.bpm
    off = (group.beat_phase_s - group.position_s + group.position_at - beat_epoch) % period
    return min(off, period - off) < 0.001


def test_a_tap_on_a_song_deezer_has_no_tempo_for_sets_it(service, store, lookups, clock):
    lookups.answer = lambda artist, title: None
    first = _read(service, clock, _group())
    assert service.wait_idle() and store.tempo(KEY) == TempoRow(None, "deezer", T0)
    clock.now = T0 + 5
    service.tap(LIVING, 96.0, BEAT)
    assert store.tempo(KEY) == TempoRow(96.0, "tap", T0 + 5)
    clock.now = T0 + 10
    second = _read(service, clock, _group(position_s=40, position_at=T0 + 10), prev=first)
    assert _tempo(second)[::2] == (96.0, "tap")
    assert _locked_to(second, BEAT)
    assert service.wait_idle() and len(lookups.calls) == 1  # not asked again


@pytest.mark.parametrize("tapped", [120.0, 129.0, 111.0, 62.0, 58.0, 236.0])
def test_a_tap_near_deezers_tempo_its_half_or_double_keeps_deezers(service, store, clock, tapped):
    store.remember_tempo(KEY, 120.0, "deezer", T0)
    first = _read(service, clock, _group())
    clock.now = T0 + 5
    service.tap(LIVING, tapped, BEAT)
    assert store.tempo(KEY) == TempoRow(120.0, "deezer", T0)  # the song's tempo as it was
    second = _read(service, clock, _group(position_s=35, position_at=T0 + 5), prev=first)
    assert _tempo(second)[::2] == (120.0, "deezer")
    assert _locked_to(second, BEAT)  # the beat is the tap's all the same
    paused = _group(position_s=36, position_at=T0 + 6, transport="PAUSED_PLAYBACK")
    paused = _read(service, clock, paused, prev=second)
    assert _tempo(paused) == (120.0, None, "deezer")


@pytest.mark.parametrize("tapped", [130.0, 144.0, 96.0, 75.0, 180.0])
def test_a_tap_clearly_off_deezers_tempo_sets_the_songs(service, store, clock, tapped):
    store.remember_tempo(KEY, 120.0, "deezer", T0)
    first = _read(service, clock, _group())
    clock.now = T0 + 5
    service.tap(LIVING, tapped, BEAT)
    assert store.tempo(KEY) == TempoRow(tapped, "tap", T0 + 5)
    second = _read(service, clock, _group(position_s=35, position_at=T0 + 5), prev=first)
    assert _tempo(second)[::2] == (tapped, "tap")
    assert _locked_to(second, BEAT)


def test_a_tapped_beat_stays_put_across_readings_whatever_their_rounding(service, clock):
    reading = _read(service, clock, _group())
    service.tap(LIVING, 120.0, BEAT)
    phases = set()
    # The speakers count whole seconds: 40.9 s reads 40, 50.2 s reads 50, 60.99 s reads 60.
    for at, position in [(0, 30), (10.9, 40), (20.2, 50), (30.99, 60)]:
        clock.now = T0 + at
        group = _group(position_s=position, position_at=T0 + at)
        reading = service.annotate(_state(group), reading, clock.now)
        assert _tempo(reading)[::2] == (120.0, "tap"), at
        assert _locked_to(reading, BEAT), at
        phases.add(round(_tempo(reading)[1], 6))
    assert len(phases) > 1  # each reading's phase is its own


def test_a_tap_holds_while_the_track_plays_on(service, clock):
    reading = _read(service, clock, _group())
    service.tap(LIVING, 120.0, BEAT)
    for at, position in [(10, 42), (20, 50), (80, 109)]:  # 2 s and 1 s off: no seek
        clock.now = T0 + at
        group = _group(position_s=position, position_at=T0 + at)
        reading = service.annotate(_state(group), reading, clock.now)
        assert _tempo(reading)[::2] == (120.0, "tap"), at
        assert _locked_to(reading, BEAT), at


@pytest.mark.parametrize("transport", ["PAUSED_PLAYBACK", "STOPPED"])
def test_a_pause_drops_the_tapped_beat_and_keeps_its_tempo(service, clock, transport):
    first = _read(service, clock, _group())
    service.tap(LIVING, 120.0, BEAT)
    clock.now = T0 + 10
    group = _group(position_s=40, position_at=T0 + 10, transport=transport)
    paused = _read(service, clock, group, prev=first)
    assert _tempo(paused) == (120.0, None, "tap")
    clock.now = T0 + 20
    again = _read(service, clock, _group(position_s=41, position_at=T0 + 20), prev=paused)
    assert _tempo(again) == (120.0, None, "tap")  # gone for good: the beat is tapped again


@pytest.mark.parametrize(("at", "position"), [(10, 44), (10, 36), (10, 0), (10, 150)])
def test_a_seek_drops_the_tapped_beat_and_the_song_keeps_its_tempo(service, clock, at, position):
    first = _read(service, clock, _group())
    service.tap(LIVING, 120.0, BEAT)
    clock.now = T0 + at
    group = _group(position_s=position, position_at=T0 + at)
    second = _read(service, clock, group, prev=first)
    assert _tempo(second) == (120.0, None, "tap")
    third = _read(
        service,
        clock,
        replace(group, position_s=position + 5, position_at=T0 + at + 5),
        prev=second,
    )
    assert _tempo(third) == (120.0, None, "tap")  # the beat is gone for good


def test_a_track_change_drops_the_tap(service, store, lookups, clock):
    lookups.answer = lambda artist, title: None
    first = _read(service, clock, _group())
    service.tap(LIVING, 120.0, BEAT)
    second = _read(service, clock, _group(track=OTHER_SONG), prev=first)  # no seek
    assert _tempo(second) == (None, None, None)
    third = _read(service, clock, _group(), prev=second)  # the first song again
    assert _tempo(third) == (120.0, None, "tap")


def test_a_new_song_on_the_same_stream_drops_the_tap(service, clock):
    stream = "x-rincon-mp3radio://radio.example.com/live"
    song = Track(title="Demo Song 1", artist="Demo Artist", uri=stream, station="Example Radio")
    first = _read(service, clock, _group(track=song))
    service.tap(LIVING, 120.0, BEAT)
    second = _read(service, clock, _group(track=song), prev=first)
    assert _tempo(second)[::2] == (120.0, "tap") and _locked_to(second, BEAT)
    next_song = replace(song, title="Demo Song 2", artist="Example Band")
    third = _read(service, clock, _group(track=next_song), prev=second)
    assert _tempo(third) == (None, None, None)


def test_a_tap_holds_for_its_own_group_only(service, store, clock):
    first = _read(service, clock, _group(), _group(PATIO, SONG))
    service.tap(LIVING, 120.0, BEAT)
    second = _read(service, clock, _group(), _group(PATIO, SONG), prev=first)
    assert _tempo(second)[::2] == (120.0, "tap") and _locked_to(second, BEAT)
    assert _tempo(second, PATIO) == (120.0, None, "tap")  # the same song, from the cache


def test_a_tap_goes_with_its_group(service, clock):
    first = _read(service, clock, _group())
    service.tap(LIVING, 120.0, BEAT)
    _read(service, clock, _group(PATIO, OTHER_SONG), prev=first)  # Living Room's group is gone
    again = _read(service, clock, _group())
    assert _tempo(again) == (120.0, None, "tap")


def test_a_tap_on_a_song_with_no_artist_holds_but_is_not_cached(service, store, clock):
    stream = Track(title="Example Radio", uri="x-rincon-mp3radio://radio.example.com/live")
    first = _read(service, clock, _group(track=stream))
    service.tap(LIVING, 100.0, BEAT)
    second = _read(service, clock, _group(track=stream), prev=first)
    assert _tempo(second)[::2] == (100.0, "tap") and _locked_to(second, BEAT)
    assert store.tempo(KEY) is None
    paused = _read(service, clock, _group(track=stream, transport="PAUSED_PLAYBACK"), prev=second)
    assert _tempo(paused) == (100.0, None, "tap")  # the tempo holds for the track still


def test_a_tap_with_no_position_sets_the_tempo_without_a_beat(service, clock):
    stream = Track(title="Example Radio", uri="x-rincon-mp3radio://radio.example.com/live")
    unknown = _group(track=stream, position_s=None, position_at=None)
    first = _read(service, clock, unknown)
    service.tap(LIVING, 100.0, BEAT)
    assert _tempo(_read(service, clock, unknown, prev=first)) == (100.0, None, "tap")


@pytest.mark.parametrize("track", [Track(), Track(title="Demo Song 1", artist="Demo Artist")])
def test_a_tap_on_a_group_with_no_track_uri_is_refused(service, clock, track):
    _read(service, clock, _group(track=track))
    with pytest.raises(NoTrack):
        service.tap(LIVING, 120.0, BEAT)


def test_a_tap_on_a_group_not_read_is_refused(service, clock):
    with pytest.raises(NoTrack):
        service.tap(LIVING, 120.0, BEAT)
    _read(service, clock, _group())
    with pytest.raises(NoTrack):
        service.tap(PATIO, 120.0, BEAT)


def test_with_tempo_lookup_off_a_tap_is_taken_and_shown(service, store, lookups, clock):
    store.set_setting(TEMPO_LOOKUP, "false")
    store.remember_tempo(KEY, 120.0, "deezer", T0)  # Deezer's, from before it was turned off
    first = _read(service, clock, _group())
    assert _tempo(first) == (None, None, None)  # no tempo of Deezer's shows
    service.tap(LIVING, 121.0, BEAT)  # near Deezer's, but Deezer is off: the tap is the tempo
    assert store.tempo(KEY) == TempoRow(121.0, "tap", T0)
    second = _read(service, clock, _group(), prev=first)
    assert _tempo(second)[::2] == (121.0, "tap") and _locked_to(second, BEAT)
    paused = _read(service, clock, _group(transport="PAUSED_PLAYBACK"), prev=second)
    assert _tempo(paused) == (121.0, None, "tap")  # the song's tapped tempo, from the cache
    assert service.wait_idle() and lookups.calls == []


def test_with_tempo_lookup_off_a_tap_that_kept_deezers_tempo_is_hidden(service, store, clock):
    store.remember_tempo(KEY, 120.0, "deezer", T0)
    first = _read(service, clock, _group())
    service.tap(LIVING, 121.0, BEAT)  # Deezer's tempo kept, the beat locked
    store.set_setting(TEMPO_LOOKUP, "false")
    second = _read(service, clock, _group(), prev=first)
    assert _tempo(second) == (None, None, None)
    store.set_setting(TEMPO_LOOKUP, "true")
    third = _read(service, clock, _group(), prev=second)
    assert _tempo(third)[::2] == (120.0, "deezer") and _locked_to(third, BEAT)


def test_a_lookup_never_replaces_a_tapped_tempo(service, store, lookups, clock):
    lookups.hold = True
    first = _read(service, clock, _group())
    assert lookups.started.wait(5)
    service.tap(LIVING, 120.0, BEAT)  # while Deezer is being asked
    lookups.release.set()
    assert service.wait_idle()
    assert store.tempo(KEY) == TempoRow(120.0, "tap", T0)
    second = _read(service, clock, _group(), prev=first)
    assert _tempo(second)[::2] == (120.0, "tap") and _locked_to(second, BEAT)


# -- logging -------------------------------------------------------------------------------------


def test_no_title_or_artist_is_ever_logged(store, notified, clock, caplog):
    caplog.set_level(logging.DEBUG)
    for name in ("httpx", "httpcore"):  # as main() sets them: a request's URL holds the query
        caplog.set_level(logging.WARNING, logger=name)
    deezer = Deezer()
    deezer.results = [_result(4, "Placeholder Trio")]
    deezer.tracks = {4: {"id": 4, "bpm": 132.0}}
    http = httpx.Client(transport=httpx.MockTransport(deezer))
    service = TempoService(store, DeezerTempo(http).lookup, lambda: True, notified, clock)
    songs = [
        Track(title=f"Secret Song {n}", artist="Placeholder Trio", uri=f"x-file-cifs://nas/s{n}")
        for n in range(4)
    ]
    try:
        reading = service.annotate(_state(_group(track=songs[0])), EMPTY, clock.now)  # a hit
        assert service.wait_idle()
        deezer.results = []
        service.annotate(_state(_group(track=songs[1])), EMPTY, clock.now)  # a miss
        assert service.wait_idle()
        deezer.replies["/search"] = lambda request: httpx.Response(429)
        service.annotate(_state(_group(track=songs[2])), EMPTY, clock.now)  # unavailable
        assert service.wait_idle()
        clock.now += BACKOFF_S
        deezer.replies["/search"] = _connection_refused
        reading = service.annotate(_state(_group(track=songs[3])), reading, clock.now)
        assert service.wait_idle()
        service.tap(LIVING, 120.0, clock.now)
        service.annotate(_state(_group(track=songs[3])), reading, clock.now)
    finally:
        service.close()
    assert len(deezer.requests) == 5
    assert [r.name for r in caplog.records if r.name.startswith("sonos_hub")]  # it does log
    for told in ("Secret Song", "secret song", "Placeholder Trio", "placeholder trio"):
        assert told not in caplog.text
