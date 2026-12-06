import threading
from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from sonos_hub import __version__, discovery
from sonos_hub.config import Settings
from sonos_hub.discovery import SpeakerInfo
from sonos_hub.gateway import (
    NotSupported,
    SonosGateway,
    SpeakerUnreachable,
    UnknownItem,
    UnknownRoom,
)
from sonos_hub.store import Store


class _Body(BaseModel):
    model_config = ConfigDict(strict=True)  # JSON types only: "50" is not a volume


class VolumeBody(_Body):
    volume: int = Field(ge=0, le=100)


class MuteBody(_Body):
    muted: bool


class JoinBody(_Body):
    coordinator: str  # the uuid of the group's coordinator


async def gateway_error(request: Request, exc: Exception) -> JSONResponse:
    """The gateway's errors as JSON: 503 names the unreachable room, 404 the kind of unknown id."""
    match exc:
        case SpeakerUnreachable(room_name=room):
            return JSONResponse({"error": "unreachable", "room": room}, status_code=503)
        case UnknownRoom():
            return JSONResponse({"error": "unknown_room"}, status_code=404)
        case UnknownItem():
            return JSONResponse({"error": "unknown_item"}, status_code=404)
        case NotSupported():
            return JSONResponse({"error": "not_supported"}, status_code=409)
    raise exc


def create_app(gateway: SonosGateway, store: Store, settings: Settings) -> FastAPI:
    app = FastAPI(title="Sonos Hub", version=__version__)
    app.state.gateway = gateway
    app.state.store = store
    app.state.settings = settings
    for error in (SpeakerUnreachable, UnknownRoom, UnknownItem, NotSupported):
        app.add_exception_handler(error, gateway_error)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        # becomes the StateHub's current state once it exists (Task 7)
        return (await run_in_threadpool(gateway.snapshot)).to_dict()

    # -- discovery ---------------------------------------------------------

    def discover_and_load() -> list[SpeakerInfo]:
        # Looked up at call time so tests can monkeypatch sonos_hub.discovery.discover.
        found = discovery.discover(settings.subnet)
        for s in found:
            store.upsert_speaker(s.uuid, s.ip, s.name, s.model)
        gateway.load(store.speakers())
        gateway.snapshot()  # becomes `await hub.refresh()` once the StateHub exists (Task 7)
        return found

    discovering = threading.Lock()  # one subnet scan at a time

    @app.post("/api/discover", response_model=None)
    async def discover() -> dict[str, list[dict[str, str]]] | JSONResponse:
        if not discovering.acquire(blocking=False):
            return JSONResponse({"error": "discover_in_progress"}, status_code=409)
        try:
            found = await run_in_threadpool(discover_and_load)
        finally:
            discovering.release()
        return {"found": [asdict(s) for s in found]}

    # -- group commands (sent to the group's coordinator) -------------------

    @app.post("/api/groups/{coord}/play", status_code=204)
    async def play(coord: str) -> None:
        await run_in_threadpool(gateway.play, coord)

    @app.post("/api/groups/{coord}/pause", status_code=204)
    async def pause(coord: str) -> None:
        await run_in_threadpool(gateway.pause, coord)

    @app.post("/api/groups/{coord}/next", status_code=204)
    async def next_track(coord: str) -> None:
        await run_in_threadpool(gateway.next, coord)

    @app.post("/api/groups/{coord}/previous", status_code=204)
    async def previous_track(coord: str) -> None:
        await run_in_threadpool(gateway.previous, coord)

    @app.post("/api/groups/{coord}/volume", status_code=204)
    async def set_group_volume(coord: str, body: VolumeBody) -> None:
        await run_in_threadpool(gateway.set_group_volume, coord, body.volume)

    # -- room commands -----------------------------------------------------

    @app.post("/api/rooms/{uuid}/volume", status_code=204)
    async def set_volume(uuid: str, body: VolumeBody) -> None:
        await run_in_threadpool(gateway.set_volume, uuid, body.volume)

    @app.post("/api/rooms/{uuid}/mute", status_code=204)
    async def set_mute(uuid: str, body: MuteBody) -> None:
        await run_in_threadpool(gateway.set_mute, uuid, body.muted)

    @app.post("/api/rooms/{uuid}/join", status_code=204)
    async def join(uuid: str, body: JoinBody) -> None:
        await run_in_threadpool(gateway.join, uuid, body.coordinator)

    @app.post("/api/rooms/{uuid}/unjoin", status_code=204)
    async def unjoin(uuid: str) -> None:
        await run_in_threadpool(gateway.unjoin, uuid)

    @app.post("/api/party", status_code=204)
    async def party() -> None:
        await run_in_threadpool(gateway.party)

    return app
