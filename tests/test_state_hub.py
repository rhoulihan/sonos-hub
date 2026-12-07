"""StateHub against the FakeGateway: debounced refreshes, change-only broadcasts, subscribers."""

import asyncio
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

import pytest

from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.model import Group, Room, SystemState, Track
from sonos_hub.state_hub import QUEUE_SIZE, StateHub

pytestmark = pytest.mark.anyio


class CountingFake(FakeGateway):
    """A FakeGateway that counts its snapshots, and keeps the probe_down of each."""

    def __init__(self) -> None:
        super().__init__()
        self.snapshots = 0
        self.probes: list[bool] = []

    def snapshot(self, probe_down: bool = False) -> SystemState:
        self.snapshots += 1
        self.probes.append(probe_down)
        return super().snapshot()


class BrokenFake(CountingFake):
    """Every snapshot fails while `broken` is set, as when no speaker can be read."""

    broken = True

    def snapshot(self, probe_down: bool = False) -> SystemState:
        if self.broken:
            self.snapshots += 1
            raise OSError("no route to host")
        return super().snapshot(probe_down)


class GatedFake(CountingFake):
    """After `hold()`, the next snapshot reads the state, then waits for `release` to return it."""

    def __init__(self) -> None:
        super().__init__()
        self.held, self.release = threading.Event(), threading.Event()
        self._hold = False

    def hold(self) -> None:
        self._hold = True

    def snapshot(self, probe_down: bool = False) -> SystemState:
        state = super().snapshot(probe_down)
        if self._hold:
            self._hold = False
            self.held.set()
            self.release.wait(5)
        return state


def _uuid(gateway: FakeGateway, name: str) -> str:
    return next(u for u, r in gateway.snapshot().rooms.items() if r.name == name)


@asynccontextmanager
async def running(
    gateway: FakeGateway, read_once: bool = True, **options: Any
) -> AsyncIterator[StateHub]:
    """A started hub; with `read_once`, once its first reading (in the background) is done."""
    hub = StateHub(gateway, asyncio.get_running_loop(), **options)
    await hub.start()
    try:
        if read_once:
            await until(lambda: hub.ready)
        yield hub
    finally:
        await hub.stop()


async def until(condition: Callable[[], bool], timeout: float = 2) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        await asyncio.sleep(0.01)


def drain(queue: asyncio.Queue) -> list[dict]:
    return [queue.get_nowait() for _ in range(queue.qsize())]


# -- the brief's tests -------------------------------------------------------------------------


async def test_burst_of_notifies_coalesces_to_one_refresh():
    g = CountingFake()
    hub = StateHub(g, asyncio.get_running_loop(), debounce_s=0.05)
    await hub.start()
    try:
        await until(lambda: hub.ready)
        g.snapshots = 0
        for _ in range(10):
            hub.notify()
        await asyncio.sleep(0.15)
        assert g.snapshots == 1
    finally:
        await hub.stop()


async def test_unchanged_state_not_broadcast():
    async with running(CountingFake()) as hub:
        q = hub.subscribe()
        await hub.refresh()
        await hub.refresh()
        assert q.qsize() == 0


# -- refresh and broadcast ---------------------------------------------------------------------


async def test_start_reads_the_state_in_the_background():
    g = GatedFake()
    g.hold()  # every speaker unplugged: the first reading takes a while
    async with running(g, read_once=False) as hub:
        assert not hub.ready and hub.state == SystemState(rooms={}, groups=())
        await until(g.held.is_set)
        g.release.set()
        await until(lambda: hub.ready)
        assert hub.state == g.snapshot()


class EmptyHouse(CountingFake):
    """No speaker known yet: before the first Discover."""

    def snapshot(self, probe_down: bool = False) -> SystemState:
        return SystemState(rooms={}, groups=())


async def test_the_first_reading_is_broadcast_even_if_the_house_is_empty():
    async with running(EmptyHouse(), read_once=False) as hub:
        q = hub.subscribe()  # before the first reading, which is the same as the empty start
        message = await asyncio.wait_for(q.get(), 1)
        assert message == {"type": "state", "state": {"rooms": {}, "groups": []}}
        assert hub.ready


async def test_change_is_broadcast_to_every_subscriber():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    async with running(g, debounce_s=60) as hub:  # only the explicit refresh below runs
        a, b = hub.subscribe(), hub.subscribe()
        g.set_mute(patio, True)
        await hub.refresh()
        expected = {"type": "state", "state": g.snapshot().to_dict()}
        assert drain(a) == [expected] and drain(b) == [expected]
        assert hub.state.rooms[patio].muted


async def test_unsubscribed_queue_gets_nothing():
    g = FakeGateway()
    async with running(g, debounce_s=60) as hub:
        q = hub.subscribe()
        hub.unsubscribe(q)
        hub.unsubscribe(q)  # twice is harmless
        g.set_mute(_uuid(g, "Patio"), True)
        await hub.refresh()
        assert q.empty()


async def test_slow_subscriber_keeps_only_the_latest_messages():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    async with running(g, debounce_s=60) as hub:
        q = hub.subscribe()  # never read while ten changes go out
        for volume in range(1, 11):
            g.set_volume(patio, volume)
            await hub.refresh()
        volumes = [m["state"]["rooms"][patio]["volume"] for m in drain(q)]
        assert volumes == list(range(11 - QUEUE_SIZE, 11))  # the oldest were dropped


async def test_an_older_slow_reading_never_replaces_a_newer_one():
    g = GatedFake()
    patio = _uuid(g, "Patio")
    async with running(g, debounce_s=60) as hub:
        g.hold()
        older = asyncio.create_task(hub.refresh())  # reads Patio unmuted, then stalls
        await until(g.held.is_set)
        g.set_mute(patio, True)
        newer = asyncio.create_task(hub.refresh())
        await asyncio.sleep(0.05)
        g.release.set()
        await asyncio.gather(older, newer)
        assert hub.state.rooms[patio].muted


async def test_refreshes_waiting_behind_a_running_one_share_one_reading():
    g = GatedFake()
    async with running(g, debounce_s=60) as hub:
        g.hold()
        running_one = asyncio.create_task(hub.refresh())
        await until(g.held.is_set)
        g.snapshots = 0
        waiting = [asyncio.create_task(hub.refresh()) for _ in range(5)]
        await asyncio.sleep(0.05)
        g.release.set()
        await asyncio.gather(running_one, *waiting)
        assert g.snapshots == 1  # the five callers shared the reading after the running one


# -- a playing track's position ------------------------------------------------------------------

PATIO = Room("P", "Patio", "Connect:Amp", "192.168.1.24", 20, False, True, ("P",))
SONG = Group("P", ("P",), "PLAYING", Track(title="Song"), 20, position_s=60, position_at=1000.0)


class Scripted(CountingFake):
    """A house of one group, read as the test sets it: `group`."""

    def __init__(self, group: Group) -> None:
        super().__init__()
        self.group = group

    def snapshot(self, probe_down: bool = False) -> SystemState:
        self.snapshots += 1
        return SystemState(rooms={"P": PATIO}, groups=(self.group,))


async def _pushes(g: Scripted, hub: StateHub, *readings: Group) -> list[dict | None]:
    """For each reading in turn: the group pushed for it, or None if nothing was."""
    q = hub.subscribe()
    pushed: list[dict | None] = []
    for reading in readings:
        g.group = reading
        await hub.refresh()
        messages = drain(q)
        assert len(messages) <= 1
        pushed.append(messages[0]["state"]["groups"][0] if messages else None)
        assert hub.state.groups == (reading,)  # the latest reading, pushed or not
    return pushed


@pytest.mark.parametrize("drift", [0, 2, -2])
async def test_a_position_moving_as_expected_is_not_pushed(drift):
    g = Scripted(SONG)
    async with running(g, debounce_s=60) as hub:
        later = replace(SONG, position_s=90 + drift, position_at=1030.0)
        assert await _pushes(g, hub, later) == [None]


@pytest.mark.parametrize("jump", [3, -3, 120])
async def test_a_position_that_jumps_more_than_2_s_is_pushed(jump):
    g = Scripted(SONG)
    async with running(g, debounce_s=60) as hub:
        seek = replace(SONG, position_s=90 + jump, position_at=1030.0)
        assert await _pushes(g, hub, seek) == [seek.to_dict()]


async def test_drift_is_measured_from_the_reading_last_pushed():
    """What the clients run on: small drifts in a row add up to a push."""
    g = Scripted(SONG)
    async with running(g, debounce_s=60) as hub:
        second = replace(SONG, position_s=92, position_at=1030.0)
        third = replace(SONG, position_s=124, position_at=1060.0)  # 2 s from the second
        assert await _pushes(g, hub, second, third) == [None, third.to_dict()]


async def test_a_stopped_position_read_again_is_not_pushed_but_one_moved_is():
    paused = replace(SONG, transport="PAUSED_PLAYBACK")
    g = Scripted(paused)
    async with running(g, debounce_s=60) as hub:
        again = replace(paused, position_at=1030.0)
        seek = replace(paused, position_s=61, position_at=1060.0)
        assert await _pushes(g, hub, again, seek) == [None, seek.to_dict()]


async def test_any_other_change_is_pushed_with_the_position():
    g = Scripted(SONG)
    async with running(g, debounce_s=60) as hub:
        louder = replace(SONG, group_volume=30, position_s=90, position_at=1030.0)
        playing = replace(SONG, position_s=None, position_at=None)  # line-in, say
        assert await _pushes(g, hub, louder, playing) == [louder.to_dict(), playing.to_dict()]


# A tapped beat's phase is in its reading's own position (TempoService), so a reading that rounds
# the position another way has another phase for the same beat. LOCKED's beat, by the hub's clock:
# phase - position + position_at = 0.2 - 60 + 1000 = 940.2, a beat each 0.5 s.
LOCKED = replace(SONG, bpm=120.0, beat_phase_s=0.2, tempo_source="tap")


async def test_a_beat_phase_moving_with_its_position_is_not_pushed():
    g = Scripted(LOCKED)
    async with running(g, debounce_s=60) as hub:
        later = replace(LOCKED, position_s=90, position_at=1030.9, beat_phase_s=0.3)  # 941.2
        assert await _pushes(g, hub, later) == [None]


async def test_a_beat_tapped_anew_is_pushed_and_so_is_one_lost():
    g = Scripted(LOCKED)
    async with running(g, debounce_s=60) as hub:
        retapped = replace(LOCKED, position_s=90, position_at=1030.0, beat_phase_s=0.4)  # 940.4
        lost = replace(retapped, beat_phase_s=None)
        found = replace(lost, beat_phase_s=0.1)
        assert await _pushes(g, hub, retapped, lost, found) == [
            retapped.to_dict(),
            lost.to_dict(),
            found.to_dict(),
        ]


# -- notify, reconcile and the hub's lifetime ----------------------------------------------------


async def test_gateway_change_is_pushed_after_the_debounce():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    async with running(g, debounce_s=0.05) as hub:
        q = hub.subscribe()
        g.set_volume(patio, 55)  # the fake notifies, as a UPnP event does
        message = await asyncio.wait_for(q.get(), 1)
        assert message["state"]["rooms"][patio]["volume"] == 55


async def test_notify_from_another_thread_wakes_the_loop():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    async with running(g, debounce_s=0.05) as hub:
        q = hub.subscribe()
        g.offline.add(patio)  # a change the fake does not report itself
        # As SoCo's listener thread does, once the loop is asleep waiting on the queue.
        threading.Timer(0.05, hub.notify).start()
        message = await asyncio.wait_for(q.get(), 1)
        assert message["state"]["rooms"][patio]["online"] is False


async def test_reconcile_picks_up_a_change_no_event_reported():
    g = FakeGateway()
    patio = _uuid(g, "Patio")
    async with running(g, reconcile_s=0.05) as hub:
        g.offline.add(patio)  # an unplugged speaker sends no event
        await until(lambda: not hub.state.rooms[patio].online)


async def test_only_the_reconcile_and_the_first_reading_probe_down_speakers():
    g = CountingFake()
    async with running(g, debounce_s=0.05, reconcile_s=0.3) as hub:
        assert g.probes == [True]  # the first reading: nothing is known yet
        await hub.refresh()  # as after a command
        hub.notify()  # as for an event
        await until(lambda: len(g.probes) == 3)
        assert g.probes == [True, False, False]
        await until(lambda: len(g.probes) == 4)  # the reconcile
        assert g.probes[3] is True


async def test_a_shared_reading_probes_if_any_caller_asked_it_to():
    g = GatedFake()
    async with running(g, debounce_s=60) as hub:
        g.hold()
        running_one = asyncio.create_task(hub.refresh())
        await until(g.held.is_set)
        g.probes.clear()
        waiting = [
            asyncio.create_task(hub.refresh()),
            asyncio.create_task(hub.refresh(probe_down=True)),  # the reconcile joins in
            asyncio.create_task(hub.refresh()),
        ]
        await asyncio.sleep(0.05)
        g.release.set()
        await asyncio.gather(running_one, *waiting)
        assert g.probes == [True]
        await hub.refresh()
        assert g.probes == [True, False]  # the next one is a plain reading again


async def test_hub_starts_empty_when_the_first_refresh_fails_and_keeps_reconciling(caplog):
    g = BrokenFake()
    async with running(g, read_once=False, reconcile_s=0.05) as hub:
        await until(lambda: "refresh failed" in caplog.text)
        assert hub.state == SystemState(rooms={}, groups=()) and not hub.ready
        g.broken = False
        await until(lambda: len(hub.state.rooms) == 4)


async def test_stop_cancels_a_pending_refresh_and_ignores_later_notifies():
    g = CountingFake()
    hub = StateHub(g, asyncio.get_running_loop(), debounce_s=0.05)
    await hub.start()
    await until(lambda: hub.ready)
    hub.notify()
    await asyncio.sleep(0)  # the notify is scheduled
    await hub.stop()
    g.snapshots = 0
    hub.notify()
    await asyncio.sleep(0.15)
    assert g.snapshots == 0


def test_notify_after_the_loop_closed_is_ignored():
    loop = asyncio.new_event_loop()
    hub = StateHub(FakeGateway(), loop)
    loop.close()
    hub.notify()  # SoCo's listener thread may deliver one last event during shutdown


# -- the annotate hook (the TempoService's) --------------------------------------------------------


class Annotations:
    """An annotate hook: each call kept (the reading, the one before, the time, the thread), each
    reading returned with every group's bpm set to the call's number; `broken` makes it raise."""

    def __init__(self) -> None:
        self.calls: list[tuple[SystemState, SystemState, float, threading.Thread]] = []
        self.broken = False

    def __call__(self, state: SystemState, prev: SystemState, now: float) -> SystemState:
        self.calls.append((state, prev, now, threading.current_thread()))
        if self.broken:
            raise KeyError("Demo Song 1")  # its message would hold a title
        bpm = float(len(self.calls))
        return replace(state, groups=tuple(replace(g, bpm=bpm) for g in state.groups))


async def test_each_reading_is_annotated_in_the_reading_thread_before_it_is_kept_and_pushed():
    g = FakeGateway()
    annotate = Annotations()
    hub = StateHub(g, asyncio.get_running_loop(), debounce_s=60, annotate=annotate)
    q = hub.subscribe()
    before = time.time()
    await hub.start()
    try:
        await until(lambda: hub.ready)
        await hub.refresh()  # the same reading, annotated again: a change
        [(first, empty, at, thread), (_, prev, _, _)] = annotate.calls
        assert first == g.snapshot() and empty == SystemState(rooms={}, groups=())
        assert before <= at <= time.time()
        assert thread is not threading.current_thread()  # not the event loop's
        assert prev == replace(first, groups=tuple(replace(x, bpm=1.0) for x in first.groups))
        assert {x.bpm for x in hub.state.groups} == {2.0}
        pushed = [m["state"]["groups"][0]["bpm"] for m in drain(q)]
        assert pushed == [1.0, 2.0]
    finally:
        await hub.stop()


async def test_a_reading_whose_annotation_fails_is_kept_as_read(caplog):
    g = FakeGateway()
    annotate = Annotations()
    annotate.broken = True
    async with running(g, annotate=annotate) as hub:
        assert hub.state == g.snapshot()
    assert "KeyError" in caplog.text and "Demo Song" not in caplog.text
