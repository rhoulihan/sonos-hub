"""The entrypoint: logging set up from the settings, then the app on uvicorn."""

import logging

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
    assert served == [{"host": "0.0.0.0", "port": 8099, "log_level": "warning", "log_config": None}]
