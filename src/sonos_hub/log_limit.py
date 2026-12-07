"""Warnings that would otherwise repeat at every refresh, kept to one per room and kind a while."""

import logging
import threading
import time
from collections.abc import Callable

REPEAT_S = 600  # a warning already logged is logged again at most once per 10 minutes


class LimitedWarnings:
    """A logger's warnings about rooms (or anything else, by name), each (room, kind) logged
    rarely.

    The first is logged with its exception's traceback, if given one; the same again at most once
    every REPEAT_S seconds (by `clock`), without one.
    """

    def __init__(self, logger: logging.Logger, clock: Callable[[], float] = time.monotonic) -> None:
        self._logger = logger
        self._clock = clock
        self._lock = threading.Lock()
        self._last: dict[tuple[str, str], float] = {}  # (room, kind) -> when last logged

    def warning(
        self, room: str, kind: str, message: str, *args: object, error: BaseException | None = None
    ) -> None:
        now = self._clock()
        with self._lock:
            last = self._last.get((room, kind))
            if last is not None and now - last < REPEAT_S:
                return
            self._last[(room, kind)] = now
        self._logger.warning(message, *args, exc_info=error if last is None else None)
