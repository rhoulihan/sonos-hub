"""UPnP event subscriptions for the visible speakers, kept alive across reboots and renewals."""

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial

import soco.events
from soco import SoCo, config

from sonos_hub.log_limit import LimitedWarnings
from sonos_hub.model import SystemState

_LOG = logging.getLogger(__name__)

# The services whose events change a room: playback, volume and mute, grouping.
SERVICES = ("avTransport", "renderingControl", "zoneGroupTopology")
# Seconds each subscription asks for. SoCo renews it before then, so a speaker that rebooted (and
# forgot it) fails that renewal within minutes, and the next refresh subscribes it again.
SUBSCRIPTION_S = 600


@dataclass
class _Speaker:
    """One room's speaker: the address it was subscribed at and its subscriptions."""

    ip: str
    subscriptions: list[soco.events.Subscription] = field(default_factory=list)

    @property
    def live(self) -> bool:
        """Every service subscribed and none cancelled (SoCo cancels one whose renewal failed)."""
        return len(self.subscriptions) == len(SERVICES) and all(
            s.is_subscribed for s in self.subscriptions
        )


class EventSubscriptions:
    """Every visible online speaker's events, reported to one `on_change` on SoCo's listener thread.

    start() points SoCo's threaded listener at `port`; nothing is subscribed until sync() gets a
    snapshot. Each sync() subscribes the online rooms without live subscriptions: never
    subscribed, cancelled after a failed renewal, moved to a new address, or just back online (a
    rebooted speaker has forgotten its subscriptions). A failure is logged (rarely, if it keeps
    failing) and retried at the next sync, so the hub's 60 s reconcile also heals subscriptions.
    The listener's address is logged once it listens.
    """

    def __init__(self, port: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._port = port
        self._lock = threading.Lock()  # held across network calls: subscriptions change in turn
        self._on_change: Callable[[], None] | None = None
        self._speakers: dict[str, _Speaker] = {}  # room uuid -> its subscriptions
        self._online: set[str] = set()  # the rooms online at the last sync
        self._warnings = LimitedWarnings(_LOG, clock)
        self._listener_logged = False

    def start(self, on_change: Callable[[], None]) -> None:
        config.EVENT_LISTENER_PORT = self._port
        # SoCo's listener read the port when soco.events was imported; set it there too.
        soco.events.event_listener.requested_port_number = self._port
        with self._lock:
            self._on_change = on_change

    def sync(self, state: SystemState) -> None:
        """Subscribe every online room in `state` that lacks live subscriptions."""
        with self._lock:
            on_change = self._on_change
            if on_change is None:
                return
            online = {uuid: room for uuid, room in state.rooms.items() if room.online and room.ip}
            for uuid, room in online.items():
                speaker = self._speakers.get(uuid)
                if speaker is not None:
                    if speaker.ip == room.ip and speaker.live and uuid in self._online:
                        continue
                    _unsubscribe(speaker.subscriptions)
                self._speakers[uuid] = self._subscribe(room.name, room.ip, on_change)
            self._online = set(online)
            self._log_listener()

    def reset(self) -> None:
        """Drop every subscription; the next sync subscribes afresh (after a Discover)."""
        with self._lock:
            self._drop_all()

    def close(self) -> None:
        """Unsubscribe everything and stop SoCo's event listener."""
        with self._lock:
            self._on_change = None
            self._drop_all()
        soco.events.event_listener.stop()

    def _subscribe(self, name: str, ip: str, on_change: Callable[[], None]) -> _Speaker:
        speaker = _Speaker(ip)
        sink = _ChangeSink(on_change)
        for service in SERVICES:
            try:
                service_proxy = getattr(SoCo(ip), service)
                subscription = service_proxy.subscribe(
                    requested_timeout=SUBSCRIPTION_S, auto_renew=True, event_queue=sink
                )
            # Broad: SoCo's listener, renewal thread and header parsing fail in many ways, and
            # a room without events must not stop the others or the snapshot.
            except Exception as e:  # noqa: BLE001
                self._warnings.warning(
                    name,
                    "subscribe",
                    "no events from %s yet, retrying at the next refresh: %r",
                    name,
                    e,
                    error=e,
                )
                break  # its other services would fail the same way
            subscription.auto_renew_fail = partial(self._renewal_failed, name)
            speaker.subscriptions.append(subscription)
        return speaker

    def _renewal_failed(self, name: str, error: Exception) -> None:
        """Called on SoCo's renewal thread; SoCo has cancelled the subscription."""
        self._warnings.warning(
            name, "renewal", "events from %s lapsed, renewal failed: %s", name, error, error=error
        )
        on_change = self._on_change
        if on_change is not None:
            on_change()  # the refresh that follows resubscribes it, if the speaker answers

    def _log_listener(self) -> None:
        """Log where SoCo's event listener listens, once it does (the first subscription starts
        it): a warning if not on the configured port, which something else holds."""
        listener = soco.events.event_listener
        if self._listener_logged or not listener.is_running:
            return
        self._listener_logged = True
        ip, port = listener.address
        if port == self._port:
            _LOG.info("UPnP event listener on %s:%d", ip, port)
        else:
            _LOG.warning(
                "UPnP event listener on %s:%d, not the configured port %d, which is in use:"
                " a firewall must let the speakers reach %d",
                ip,
                port,
                self._port,
                port,
            )

    def _drop_all(self) -> None:
        speakers, self._speakers, self._online = self._speakers, {}, set()
        _unsubscribe([s for speaker in speakers.values() for s in speaker.subscriptions])


class _ChangeSink:
    """A subscription's event queue that reports each event instead of keeping it.

    Set before the SUBSCRIBE goes out, so even the speaker's initial event is reported.
    """

    def __init__(self, on_change: Callable[[], None]) -> None:
        self._on_change = on_change

    def put(self, event: object) -> None:
        self._on_change()


def _unsubscribe(subscriptions: list[soco.events.Subscription]) -> None:
    # At once: each one to a speaker that is gone waits out its own timeout.
    with ThreadPoolExecutor(max_workers=8) as pool:
        for subscription in subscriptions:
            pool.submit(subscription.unsubscribe, strict=False)  # failures are logged by SoCo
