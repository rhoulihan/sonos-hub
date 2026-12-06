import asyncio
import contextlib
import logging
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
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
from sonos_hub.state_hub import StateHub
from sonos_hub.store import Store

_LOG = logging.getLogger(__name__)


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
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        hub = StateHub(gateway, asyncio.get_running_loop())
        app.state.hub = hub
        try:
            await hub.start()
            yield
        finally:
            await hub.stop()
            await run_in_threadpool(gateway.close)
            store.close()

    app = FastAPI(title="Sonos Hub", version=__version__, lifespan=lifespan)
    app.state.gateway = gateway
    app.state.store = store
    app.state.settings = settings
    for error in (SpeakerUnreachable, UnknownRoom, UnknownItem, NotSupported):
        app.add_exception_handler(error, gateway_error)

    def hub() -> StateHub:
        return app.state.hub

    async def command(action: Callable[..., None], *args: object) -> None:
        """Run a gateway command, then refresh, so the state is current even if no event comes."""
        try:
            await run_in_threadpool(action, *args)
        except SpeakerUnreachable:
            # The gateway now holds the speaker down, so this reading skips it and is quick.
            try:
                await hub().refresh()
            except Exception:  # noqa: BLE001 -- the 503 matters more than a fresh state
                _LOG.exception("state refresh after an unreachable room failed")
            raise
        await hub().refresh()

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        return hub().state.to_dict()

    @app.websocket("/ws")
    async def live(websocket: WebSocket) -> None:
        """The full state on connect, then again on every change. The client sends nothing."""
        await websocket.accept()
        queue = hub().subscribe()
        first = {"type": "state", "state": hub().state.to_dict()}
        push = asyncio.create_task(_push(websocket, first, queue))
        try:
            # receive() returns the disconnect as soon as the client goes, even while idle.
            while (await websocket.receive())["type"] != "websocket.disconnect":
                pass
        finally:
            hub().unsubscribe(queue)
            push.cancel()

    # -- discovery ---------------------------------------------------------

    def discover_and_load() -> list[SpeakerInfo]:
        # Looked up at call time so tests can monkeypatch sonos_hub.discovery.discover.
        found = discovery.discover(settings.subnet)
        for s in found:
            store.upsert_speaker(s.uuid, s.ip, s.name, s.model)
        gateway.load(store.speakers())
        return found

    discovering = threading.Lock()  # one subnet scan at a time

    @app.post("/api/discover", response_model=None)
    async def discover() -> dict[str, list[dict[str, str]]] | JSONResponse:
        if not discovering.acquire(blocking=False):
            return JSONResponse({"error": "discover_in_progress"}, status_code=409)
        try:
            found = await run_in_threadpool(discover_and_load)
            await hub().refresh()
        finally:
            discovering.release()
        return {"found": [asdict(s) for s in found]}

    # -- group commands (sent to the group's coordinator) -------------------

    @app.post("/api/groups/{coord}/play", status_code=204)
    async def play(coord: str) -> None:
        await command(gateway.play, coord)

    @app.post("/api/groups/{coord}/pause", status_code=204)
    async def pause(coord: str) -> None:
        await command(gateway.pause, coord)

    @app.post("/api/groups/{coord}/next", status_code=204)
    async def next_track(coord: str) -> None:
        await command(gateway.next, coord)

    @app.post("/api/groups/{coord}/previous", status_code=204)
    async def previous_track(coord: str) -> None:
        await command(gateway.previous, coord)

    @app.post("/api/groups/{coord}/volume", status_code=204)
    async def set_group_volume(coord: str, body: VolumeBody) -> None:
        await command(gateway.set_group_volume, coord, body.volume)

    # -- room commands -----------------------------------------------------

    @app.post("/api/rooms/{uuid}/volume", status_code=204)
    async def set_volume(uuid: str, body: VolumeBody) -> None:
        await command(gateway.set_volume, uuid, body.volume)

    @app.post("/api/rooms/{uuid}/mute", status_code=204)
    async def set_mute(uuid: str, body: MuteBody) -> None:
        await command(gateway.set_mute, uuid, body.muted)

    @app.post("/api/rooms/{uuid}/join", status_code=204)
    async def join(uuid: str, body: JoinBody) -> None:
        await command(gateway.join, uuid, body.coordinator)

    @app.post("/api/rooms/{uuid}/unjoin", status_code=204)
    async def unjoin(uuid: str) -> None:
        await command(gateway.unjoin, uuid)

    @app.post("/api/party", status_code=204)
    async def party() -> None:
        await command(gateway.party)

    return app


async def _push(
    websocket: WebSocket, first: dict[str, Any], queue: asyncio.Queue[dict[str, Any]]
) -> None:
    """Send `first`, then every message from `queue`, until the client is gone."""
    with contextlib.suppress(WebSocketDisconnect):
        message = first
        while True:
            await websocket.send_json(message)
            message = await queue.get()
