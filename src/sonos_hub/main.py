import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI

from sonos_hub import art_proxy, fake_art
from sonos_hub.api import create_app
from sonos_hub.config import Settings
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.fake_spotify import FakeSpotifyAuth, FakeSpotifyLibrary
from sonos_hub.gateway import SonosGateway
from sonos_hub.guard import answers_to
from sonos_hub.soco_gateway import SocoGateway
from sonos_hub.store import Store
from sonos_hub.tempo import FakeTempo

_LOG = logging.getLogger(__name__)

# Caddy, on this machine, passes an https request on with X-Forwarded-Proto: https. Believed from
# here only, it makes the request's scheme https, and the Host/Origin guard then matches the
# page's https Origin (port 443) against it.
TRUSTED_PROXY = "127.0.0.1"


def build_gateway(settings: Settings, store: Store) -> SonosGateway:
    if settings.fake:
        return FakeGateway()
    gateway = SocoGateway(settings.event_port, store.speaker_rows)
    gateway.load(store.speakers())  # the speakers cached by the last Discover
    return gateway


def build_app(settings: Settings) -> FastAPI:
    """The hub. In FAKE mode it is the placeholder home in memory, Discover, Spotify and song
    tempos included, with placeholder covers of its own (fake_art), and its art pass-through has
    no network: FAKE mode never touches the network. Otherwise create_app makes the real Spotify
    sign-in and library, for settings.spotify_client_id, the art pass-through's client and the
    Deezer tempo lookup."""
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    store = Store(settings.db_path)
    gateway = build_gateway(settings, store)
    if not isinstance(gateway, FakeGateway):
        return create_app(gateway, store, settings)
    auth = FakeSpotifyAuth()
    library = FakeSpotifyLibrary(auth)
    gateway.spotify_titles.update(library.titles())  # FAKE plays show the placeholder titles
    app = create_app(
        gateway,
        store,
        settings,
        discover_speakers=gateway.discover,
        spotify_auth=auth,
        spotify_library=library,
        art_http=art_proxy.offline_client(),
        tempo_lookup=FakeTempo().lookup,
    )
    fake_art.add_route(app)
    return app


def private_files(db_path: str) -> None:
    """Make every file the hub creates from now on, and the database it may have made before
    (hub.db, -wal and -shm), readable by the hub's own user only: hub.db holds the Spotify
    sign-in. One the hub may not change (another user's) is warned about, not fatal."""
    os.umask(0o077)
    for path in (db_path + suffix for suffix in ("", "-wal", "-shm")):
        try:
            os.chmod(path, 0o600)
        except FileNotFoundError:
            pass
        except OSError as e:
            _LOG.warning("couldn't make %s private: %s", path, e.strerror)


def check_secure_url(settings: Settings) -> None:
    """Warn if the hub would refuse its own secure address: INSTALL sends browsers there."""
    if settings.secure_url is None:
        return
    host = urlsplit(settings.secure_url).hostname
    if not answers_to(host, settings.allowed_hosts):
        _LOG.warning(
            "SONOS_HUB_SECURE_URL names %s, which is not in SONOS_HUB_ALLOWED_HOSTS: the hub "
            "will refuse it",
            host,
        )


def main() -> None:
    settings = Settings()
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=settings.log_level
    )
    check_secure_url(settings)
    # httpx logs every request's URL at INFO, and a Spotify search's URL holds what was typed.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    private_files(settings.db_path)  # before the store opens the database
    uvicorn.run(
        build_app(settings),
        host=settings.bind,
        port=settings.port,
        log_level=settings.log_level.lower(),
        log_config=None,  # uvicorn's lines go to the root handler above, in the same format
        access_log=False,  # its lines hold each request's query: a search's is what was typed
        proxy_headers=True,
        forwarded_allow_ips=TRUSTED_PROXY,
    )


if __name__ == "__main__":
    main()
