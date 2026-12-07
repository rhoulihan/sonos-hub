import logging
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from sonos_hub.api import create_app
from sonos_hub.config import Settings
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.fake_spotify import FakeSpotifyAuth, FakeSpotifyLibrary
from sonos_hub.gateway import SonosGateway
from sonos_hub.soco_gateway import SocoGateway
from sonos_hub.store import Store


def build_gateway(settings: Settings, store: Store) -> SonosGateway:
    if settings.fake:
        return FakeGateway()
    gateway = SocoGateway(settings.event_port, store.speaker_rows)
    gateway.load(store.speakers())  # the speakers cached by the last Discover
    return gateway


def build_app(settings: Settings) -> FastAPI:
    """The hub. In FAKE mode it is the placeholder home in memory, Discover and Spotify included:
    FAKE mode never touches the network. Otherwise create_app makes the real Spotify sign-in and
    library, for settings.spotify_client_id."""
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    store = Store(settings.db_path)
    gateway = build_gateway(settings, store)
    if not isinstance(gateway, FakeGateway):
        return create_app(gateway, store, settings)
    auth = FakeSpotifyAuth()
    library = FakeSpotifyLibrary(auth)
    gateway.spotify_titles.update(library.titles())  # FAKE plays show the placeholder titles
    return create_app(
        gateway,
        store,
        settings,
        discover_speakers=gateway.discover,
        spotify_auth=auth,
        spotify_library=library,
    )


def main() -> None:
    settings = Settings()
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=settings.log_level
    )
    # httpx logs every request's URL at INFO, and a Spotify search's URL holds what was typed.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    uvicorn.run(
        build_app(settings),
        host="0.0.0.0",
        port=settings.port,
        log_level=settings.log_level.lower(),
        log_config=None,  # uvicorn's lines go to the root handler above, in the same format
        access_log=False,  # its lines hold each request's query: a search's is what was typed
    )


if __name__ == "__main__":
    main()
