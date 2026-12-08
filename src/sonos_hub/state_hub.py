"""StateHub: the current SystemState, refreshed on gateway events and pushed to subscribers."""

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from typing import Any

from sonos_hub.gateway import SonosGateway
from sonos_hub.model import SystemState

_LOG = logging.getLogger(__name__)

QUEUE_SIZE = 8  # messages a slow subscriber may lag behind; each one is a full snapshot
# How far a playing group's position may stray from where the clients reckon it is, by the
# reading they were last sent, before they are sent the new one.
DRIFT_S = 2
_POSITION = ("position_s", "position_at")
# A tapped beat's phase is in its reading's position (TempoService): it moves with it.
_MOVING = (*_POSITION, "beat_phase_s")
BEAT_S = 0.001  # two phases that put the beat this near each other by the hub's clock are one

type Message = dict[str, Any]
# Fills in what the gateway doesn't read (the TempoService's tempos): (the reading, the reading
# before it, the time) -> the reading as it is kept and pushed.
type Annotate = Callable[[SystemState, SystemState, float], SystemState]


class StateHub:
    """Holds the latest snapshot and broadcasts `{"type": "state", "state": ...}` when it changes.

    A change that is only each group's position moving as expected is not broadcast: clients
    run a playing group's position on from the reading they have (see moved_as_expected).

    The gateway's change notifications (UPnP events, on any thread) are debounced into one refresh;
    a reconcile every `reconcile_s` catches whatever no event reported, and is the only reading
    (with the first) that asks speakers that are down whether they are back. Refreshes run one at
    a time, so an older reading never replaces a newer one.

    Each reading goes through `annotate`, if given, in the reading's thread, before it is kept
    and pushed; one it fails on is kept as read.
    """

    def __init__(
        self,
        gateway: SonosGateway,
        loop: asyncio.AbstractEventLoop,
        debounce_s: float = 0.2,
        reconcile_s: float = 60,
        annotate: Annotate | None = None,
    ) -> None:
        self._gateway = gateway
        self._loop = loop
        self._debounce_s = debounce_s
        self._reconcile_s = reconcile_s
        self._annotate = annotate
        self._state = SystemState(rooms={}, groups=())
        self._sent = self._state.to_dict()  # the reading last broadcast, as the clients have it
        self._ready = False  # whether a reading has been made
        self._queues: set[asyncio.Queue[Message]] = set()
        self._reading = asyncio.Lock()
        self._queued: asyncio.Task[None] | None = None  # the next reading, not yet started
        self._probe_queued = False  # whether the next reading probes speakers that are down
        self._debounce: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._stopped = False

    @property
    def state(self) -> SystemState:
        """The latest reading; an empty house until the first one."""
        return self._state

    @property
    def ready(self) -> bool:
        """Whether the first reading has been made (it is always broadcast, even if empty)."""
        return self._ready

    # -- lifetime ----------------------------------------------------------

    async def start(self) -> None:
        """Subscribe to the gateway, then read the state and reconcile from then on.

        The first reading runs in the background, so the app serves at once even when every
        speaker is unplugged and it is slow. One that fails leaves the state empty and the hub not
        `ready`; the reconcile keeps trying.
        """
        await asyncio.to_thread(self._gateway.subscribe, self.notify)
        self._spawn(self._refresh_logged(probe_down=True))
        self._spawn(self._reconcile())

    async def stop(self) -> None:
        self._stopped = True
        if self._debounce is not None:
            self._debounce.cancel()
            self._debounce = None
        tasks = [*self._tasks, *([self._queued] if self._queued else [])]
        self._queued = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # -- refreshing --------------------------------------------------------

    async def refresh(self, probe_down: bool = False) -> None:
        """Read the gateway and broadcast the state if it changed.

        The reading starts after this call does, so it sees every change made before it. Callers
        that arrive while another reading runs share the one queued after it, which probes the
        speakers that are down (gateway.snapshot's `probe_down`) if any of them asked it to.
        """
        self._probe_queued = self._probe_queued or probe_down
        if self._queued is None:
            self._queued = self._loop.create_task(self._read_next())
        await asyncio.shield(self._queued)

    def notify(self) -> None:
        """Ask for a refresh `debounce_s` from now; safe from any thread.

        Notifies until then share that refresh, so a burst of events costs one reading.
        """
        try:
            self._loop.call_soon_threadsafe(self._schedule)
        except RuntimeError:  # the loop has closed: the app is shutting down
            pass

    async def _read_next(self) -> None:
        async with self._reading:
            self._queued = None  # this reading has started; later callers need the next one
            probe_down, self._probe_queued = self._probe_queued, False
            state = await asyncio.to_thread(self._read, probe_down)
            self._publish(state)

    def _read(self, probe_down: bool) -> SystemState:
        """A reading of the gateway, annotated (in the reading's thread)."""
        state = self._gateway.snapshot(probe_down=probe_down)
        if self._annotate is None:
            return state
        try:
            return self._annotate(state, self._state, time.time())
        except Exception as e:  # noqa: BLE001 -- the reading stands; the message may hold a title
            _LOG.warning("annotating a reading failed: %s", type(e).__name__)
            return state

    def _publish(self, state: SystemState) -> None:
        """Keep the reading, and broadcast it unless the clients' last one still holds."""
        state_dict = state.to_dict()
        self._state = state
        if self._ready and moved_as_expected(self._sent, state_dict):
            return
        self._ready = True
        self._sent = state_dict
        message: Message = {"type": "state", "state": state_dict}
        for queue in self._queues:
            if queue.full():  # a slow subscriber only needs the latest snapshot
                queue.get_nowait()
            queue.put_nowait(message)

    def _schedule(self) -> None:
        if self._stopped or self._debounce is not None:
            return
        self._debounce = self._loop.call_later(self._debounce_s, self._debounced)

    def _debounced(self) -> None:
        self._debounce = None
        self._spawn(self._refresh_logged())

    async def _reconcile(self) -> None:
        while True:
            await asyncio.sleep(self._reconcile_s)
            await self._refresh_logged(probe_down=True)

    async def _refresh_logged(self, probe_down: bool = False) -> None:
        try:
            await self.refresh(probe_down)
        except Exception:  # noqa: BLE001 -- whatever the gateway raises, the hub keeps running
            _LOG.exception("state refresh failed")  # an offline speaker doesn't fail a reading

    def _spawn(self, coroutine: Coroutine[Any, Any, None]) -> None:
        task = self._loop.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- subscribers -------------------------------------------------------

    def subscribe(self) -> asyncio.Queue[Message]:
        """A queue that receives every state change from now on (not the current state)."""
        queue: asyncio.Queue[Message] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._queues.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[Message]) -> None:
        self._queues.discard(queue)


def moved_as_expected(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Whether state `new` is `old` (both SystemState.to_dict()) but for its groups' positions,
    each where `old` has it run to: a playing group's within DRIFT_S of its old position plus the
    time between the readings, any other's the same; and their beat phases with them (_same_beat).
    """
    old_groups, new_groups = old["groups"], new["groups"]
    if len(old_groups) != len(new_groups):
        return False
    if _without(old, ("groups",)) != _without(new, ("groups",)):
        return False
    return all(_group_moved(a, b) for a, b in zip(old_groups, new_groups, strict=True))


def _group_moved(old: dict[str, Any], new: dict[str, Any]) -> bool:
    if _without(old, _MOVING) != _without(new, _MOVING) or not _same_beat(old, new):
        return False
    (was, was_at), (now, now_at) = ([g[k] for k in _POSITION] for g in (old, new))
    if new["transport"] != "PLAYING" or None in (was, was_at, now, now_at):
        return was == now
    return abs(now - (was + (now_at - was_at))) <= DRIFT_S


def _same_beat(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Whether two readings of a group (the same bpm) put its beat at the same time by the hub's
    clock: phase - position_s + position_at, within BEAT_S, a whole number of beats apart."""
    if new["bpm"] is None or any(g[k] is None for g in (old, new) for k in _MOVING):
        return old["beat_phase_s"] == new["beat_phase_s"]
    was = old["beat_phase_s"] - old["position_s"] + old["position_at"]
    now = new["beat_phase_s"] - new["position_s"] + new["position_at"]
    period = 60 / new["bpm"]
    off = (now - was) % period
    return min(off, period - off) <= BEAT_S


def _without(d: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k not in keys}
