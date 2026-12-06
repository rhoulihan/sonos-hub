from typing import Any

from fastapi import FastAPI

from sonos_hub import __version__
from sonos_hub.config import Settings
from sonos_hub.store import Store


def create_app(gateway: Any, store: Store, settings: Settings) -> FastAPI:
    # gateway becomes SonosGateway once the API routes use it.
    app = FastAPI(title="Sonos Hub", version=__version__)
    app.state.gateway = gateway
    app.state.store = store
    app.state.settings = settings

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
