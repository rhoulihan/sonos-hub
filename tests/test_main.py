"""The entrypoint: logging set up from the settings, then the app on uvicorn."""

import logging
import os
import stat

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


@pytest.fixture(autouse=True)
def umask():
    """The process's umask, put back after each test here: main() sets it."""
    before = os.umask(0o022)
    yield
    os.umask(before)


def _mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def _run_main(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SONOS_HUB_FAKE", "true")
    monkeypatch.setenv("SONOS_HUB_DB_PATH", str(tmp_path / "data" / "hub.db"))
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: None)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: None)
    main.main()


def test_the_database_and_its_side_files_are_for_the_hubs_user_only(tmp_path, monkeypatch):
    # hub.db holds the Spotify sign-in: no other user of the hub machine may read it.
    _run_main(tmp_path, monkeypatch)
    files = sorted((tmp_path / "data").iterdir())
    assert [f.name for f in files] == ["hub.db", "hub.db-shm", "hub.db-wal"]
    assert {f.name: _mode(f) for f in files} == {f.name: 0o600 for f in files}


def test_a_database_made_before_is_made_private_too(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    for name in ("hub.db", "hub.db-wal", "hub.db-shm"):  # as a hub before this one left them
        (data / name).touch()
        (data / name).chmod(0o644)
    _run_main(tmp_path, monkeypatch)
    assert {f.name: _mode(f) for f in data.iterdir()} == {
        "hub.db": 0o600,
        "hub.db-wal": 0o600,
        "hub.db-shm": 0o600,
    }


def test_a_database_the_hub_cannot_make_private_is_warned_about_not_fatal(
    tmp_path, monkeypatch, caplog
):
    # Another user's file (made by hand): the hub runs as before, and says so.
    def refused(path, mode):
        raise PermissionError(1, "Operation not permitted")

    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "hub.db").touch()
    monkeypatch.setattr(os, "chmod", refused)
    with caplog.at_level(logging.WARNING, logger="sonos_hub.main"):
        _run_main(tmp_path, monkeypatch)
    assert "couldn't make" in caplog.text and "hub.db private" in caplog.text
