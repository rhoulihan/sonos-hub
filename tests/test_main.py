"""The entrypoint: logging set up from the settings, then the app on uvicorn."""

import logging

import pytest
import uvicorn

from sonos_hub import main


def test_main_sets_up_logging_then_runs_the_app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setenv("SONOS_HUB_FAKE", "true")
    monkeypatch.setenv("SONOS_HUB_DB_PATH", str(tmp_path / "hub.db"))
    monkeypatch.setenv("SONOS_HUB_PORT", "8099")
    monkeypatch.setenv("SONOS_HUB_LOG_LEVEL", "warning")
    configured, served = [], []
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: configured.append(kwargs))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: served.append(kwargs))

    main.main()

    [config] = configured
    assert config["level"] == "WARNING"
    for field in ("%(asctime)s", "%(levelname)s", "%(name)s", "%(message)s"):
        assert field in config["format"]
    # uvicorn's own loggers keep no handlers of their own, so their lines have the same format.
    assert served == [
        {
            "host": "0.0.0.0",
            "port": 8099,
            "log_level": "warning",
            "log_config": None,
            "access_log": False,
        }
    ]


def test_main_leaves_request_lines_out_of_the_log(tmp_path, monkeypatch):
    # uvicorn's access log writes each request's path and query at INFO: a Spotify search's
    # query is what the owner typed.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SONOS_HUB_FAKE", "true")
    monkeypatch.setenv("SONOS_HUB_DB_PATH", str(tmp_path / "hub.db"))
    monkeypatch.setenv("SONOS_HUB_LOG_LEVEL", "DEBUG")
    served = []
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: None)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: served.append(kwargs))
    main.main()
    [kwargs] = served
    assert kwargs["access_log"] is False


@pytest.fixture(autouse=True)
def http_loggers():
    """httpx's and httpcore's loggers, their levels put back after each test here."""
    loggers = [logging.getLogger(name) for name in ("httpx", "httpcore")]
    levels = [logger.level for logger in loggers]
    yield loggers
    for logger, level in zip(loggers, levels, strict=True):
        logger.setLevel(level)


@pytest.mark.parametrize("level", ["DEBUG", "INFO"])
def test_main_keeps_http_request_lines_out_of_the_log(tmp_path, monkeypatch, http_loggers, level):
    # httpx logs each request's URL at INFO, and a search's URL holds what the owner typed.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SONOS_HUB_FAKE", "true")
    monkeypatch.setenv("SONOS_HUB_DB_PATH", str(tmp_path / "hub.db"))
    monkeypatch.setenv("SONOS_HUB_LOG_LEVEL", level)
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: None)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: None)

    main.main()

    assert [logger.level for logger in http_loggers] == [logging.WARNING] * 2
