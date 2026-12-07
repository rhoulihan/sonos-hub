import logging

from sonos_hub.log_limit import REPEAT_S, LimitedWarnings

LOG = logging.getLogger("test_log_limit")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _logged(caplog) -> list[tuple[str, bool]]:
    """(message, with a traceback) for each warning, then forget them."""
    records = [(r.getMessage(), r.exc_info is not None) for r in caplog.records]
    caplog.clear()
    return records


def test_first_with_traceback_then_at_most_once_per_window_without(caplog):
    clock = Clock()
    warnings = LimitedWarnings(LOG, clock)
    error = OSError("timed out")
    warnings.warning("Patio", "subscribe", "no events from %s", "Patio", error=error)
    assert _logged(caplog) == [("no events from Patio", True)]

    for _ in range(3):
        warnings.warning("Patio", "subscribe", "no events from %s", "Patio", error=error)
    clock.now += REPEAT_S - 1
    warnings.warning("Patio", "subscribe", "no events from %s", "Patio", error=error)
    assert _logged(caplog) == []

    clock.now += 1
    warnings.warning("Patio", "subscribe", "no events from %s", "Patio", error=error)
    assert _logged(caplog) == [("no events from Patio", False)]


def test_each_room_and_kind_is_limited_on_its_own(caplog):
    warnings = LimitedWarnings(LOG, Clock())
    error = ValueError("bad")
    warnings.warning("Patio", "subscribe", "a", error=error)
    warnings.warning("Patio", "unreadable", "b", error=error)
    warnings.warning("Den", "subscribe", "c", error=error)
    warnings.warning("Patio", "subscribe", "a", error=error)
    assert _logged(caplog) == [("a", True), ("b", True), ("c", True)]


def test_a_warning_without_an_error_has_no_traceback(caplog):
    clock = Clock()
    warnings = LimitedWarnings(LOG, clock)
    warnings.warning("alarm 4", "unreadable", "alarm %s left out", "4")
    warnings.warning("alarm 4", "unreadable", "alarm %s left out", "4")
    assert _logged(caplog) == [("alarm 4 left out", False)]
    clock.now += REPEAT_S
    warnings.warning("alarm 4", "unreadable", "alarm %s left out", "4")
    assert _logged(caplog) == [("alarm 4 left out", False)]
