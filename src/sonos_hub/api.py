from dataclasses import asdict
from typing import Any

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from sonos_hub import __version__, discovery
from sonos_hub.config import Settings
from sonos_hub.discovery import SpeakerInfo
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

    def discover_and_load() -> list[SpeakerInfo]:
        # Looked up at call time so tests can monkeypatch sonos_hub.discovery.discover.
        found = discovery.discover(settings.subnet)
        for s in found:
            store.upsert_speaker(s.uuid, s.ip, s.name, s.model)
        gateway.load(store.speakers())
        gateway.snapshot()  # becomes `await hub.refresh()` once the StateHub exists (Task 7)
        return found

    @app.post("/api/discover")
    async def discover() -> dict[str, list[dict[str, str]]]:
        found = await run_in_threadpool(discover_and_load)
        return {"found": [asdict(s) for s in found]}

    return app
