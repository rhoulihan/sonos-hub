from typing import Any

from fastapi import FastAPI

from sonos_hub import __version__
from sonos_hub.config import Settings


def create_app(gateway: Any, store: Any, settings: Settings) -> FastAPI:
    # gateway/store become SonosGateway/Store once those land (Tasks 2/3).
    app = FastAPI(title="Sonos Hub", version=__version__)
    app.state.gateway = gateway
    app.state.store = store
    app.state.settings = settings

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
