import asyncio
import contextlib
import logging
import os
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Path, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from sonos_hub import __version__, discovery
from sonos_hub.config import Settings
from sonos_hub.discovery import SpeakerInfo
from sonos_hub.gateway import (
    NotSupported,
    SonosGateway,
    SpeakerError,
    SpeakerUnreachable,
    UnknownItem,
    UnknownRoom,
)
from sonos_hub.guard import HostOriginGuard
from sonos_hub.model import Station
from sonos_hub.state_hub import StateHub
from sonos_hub.store import Store

_LOG = logging.getLogger(__name__)

DiscoverSpeakers = Callable[[str], list[SpeakerInfo]]  # subnet -> the speakers found on it

WS_PING_S = 20  # /ws sends {"type": "ping"} after this many seconds without a message


class _Body(BaseModel):
    model_config = ConfigDict(strict=True)  # JSON types only: "50" is not a volume


class VolumeBody(_Body):
    volume: int = Field(ge=0, le=100)


class MuteBody(_Body):
    muted: bool


class JoinBody(_Body):
    coordinator: str  # the uuid of the group's coordinator


class FavoriteBody(_Body):
    id: str  # a Sonos favorite's item id, e.g. "FV:2/3"


class StationRef(_Body):
    id: int


class StationBody(_Body):
    name: str = Field(min_length=1)
    url: str
    logo_url: str | None = None  # an <img src> in the UI

    @field_validator("url", "logo_url")
    @classmethod
    def _http_url(cls, url: str | None) -> str | None:
        """An http:// or https:// URL with a host, taken as given: whitespace anywhere is refused."""
        if url is None:
            return url
        if (
            any(c.isspace() for c in url)
            or not url.startswith(("http://", "https://"))
            or not urlsplit(url).hostname
        ):
            raise ValueError("must be an http:// or https:// URL")
        return url


QueueIndex = Annotated[int, Field(ge=0)]


class QueueIndexBody(_Body):
    index: QueueIndex


class QueueMoveBody(_Body):
    index: QueueIndex
    new_index: QueueIndex  # where the entry ends up, as in a Python list


async def gateway_error(request: Request, exc: Exception) -> JSONResponse:
    """The gateway's errors as JSON: 503 names the unreachable room, 502 the room whose reply
    couldn't be read, 404 the kind of unknown id."""
    match exc:
        case SpeakerUnreachable(room_name=room):
            return JSONResponse({"error": "unreachable", "room": room}, status_code=503)
        case SpeakerError(room_name=room):
            return JSONResponse({"error": "speaker_error", "room": room}, status_code=502)
        case UnknownRoom():
            return JSONResponse({"error": "unknown_room"}, status_code=404)
        case UnknownItem():
            return JSONResponse({"error": "unknown_item"}, status_code=404)
        case NotSupported():
            return JSONResponse({"error": "not_supported"}, status_code=409)
    raise exc


def create_app(
    gateway: SonosGateway,
    store: Store,
    settings: Settings,
    discover_speakers: DiscoverSpeakers | None = None,
) -> FastAPI:
    """The hub's API and SPA. `discover_speakers` runs POST /api/discover's search; by default
    sonos_hub.discovery.discover (multicast, then a subnet scan)."""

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
    app.add_middleware(HostOriginGuard, allowed_hosts=settings.allowed_hosts)
    app.state.gateway = gateway
    app.state.store = store
    app.state.settings = settings
    for error in (SpeakerUnreachable, SpeakerError, UnknownRoom, UnknownItem, NotSupported):
        app.add_exception_handler(error, gateway_error)

    def hub() -> StateHub:
        return app.state.hub

    async def refresh(after: str) -> None:
        """Refresh the state; a failure is only logged, since what the caller did stands."""
        try:
            await hub().refresh()
        except Exception:  # noqa: BLE001
            _LOG.exception("state refresh after %s failed", after)

    async def call[T](action: Callable[..., T], *args: object) -> T:
        """Run a gateway call in the threadpool; its 503 comes with the room shown offline.

        On SpeakerUnreachable the state is refreshed before the error goes on, so the room shows
        offline even if no event comes.
        """
        try:
            return await run_in_threadpool(action, *args)
        except SpeakerUnreachable:
            # The gateway now holds the speaker down, so this reading skips it and is quick.
            await refresh("an unreachable room")
            raise

    async def command(action: Callable[..., None], *args: object) -> None:
        """Run a gateway command, then refresh, so the state is current even if no event comes.

        The command has reached the speaker by then: a refresh that fails does not undo its 204.
        """
        await call(action, *args)
        await refresh("a command")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        return hub().state.to_dict()

    @app.websocket("/ws")
    async def live(websocket: WebSocket) -> None:
        """The full state on connect, then again on every change, and a ping after WS_PING_S
        without a message. Before the hub's first reading, the state comes with that reading.
        The client sends nothing."""
        await websocket.accept()
        queue = hub().subscribe()
        first = {"type": "state", "state": hub().state.to_dict()} if hub().ready else None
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
        # The default is looked up at call time so tests can monkeypatch it.
        found = (discover_speakers or discovery.discover)(settings.subnet)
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

    # -- favorites and radio stations --------------------------------------

    @app.get("/api/favorites")
    async def favorites() -> list[dict[str, Any]]:
        return [f.to_dict() for f in await call(gateway.favorites)]

    @app.post("/api/groups/{coord}/favorite", status_code=204)
    async def play_favorite(coord: str, body: FavoriteBody) -> None:
        await command(gateway.play_favorite, coord, body.id)

    # The store's calls are quick SQLite statements: plain `def` routes run in the threadpool.

    @app.get("/api/stations")
    def stations() -> list[dict[str, Any]]:
        return [s.to_dict() for s in store.stations()]

    @app.post("/api/stations", status_code=201)
    def add_station(body: StationBody) -> dict[str, Any]:
        return store.add_station(body.name, body.url, body.logo_url).to_dict()

    @app.put("/api/stations/{station_id}")
    def update_station(station_id: int, body: StationBody) -> dict[str, Any]:
        store.update_station(station_id, body.name, body.url, body.logo_url)
        return Station(station_id, body.name, body.url, body.logo_url).to_dict()

    @app.delete("/api/stations/{station_id}", status_code=204)
    def delete_station(station_id: int) -> None:
        store.delete_station(station_id)

    def station(station_id: int) -> Station:
        found = next((s for s in store.stations() if s.id == station_id), None)
        if found is None:
            raise UnknownItem(station_id)
        return found

    @app.post("/api/groups/{coord}/station", status_code=204)
    async def play_station(coord: str, body: StationRef) -> None:
        st = await run_in_threadpool(station, body.id)
        await command(gateway.play_uri, coord, st.url, st.name, True)

    # -- the queue of the room's group -------------------------------------

    @app.get("/api/groups/{coord}/queue")
    async def queue(coord: str) -> list[dict[str, Any]]:
        return [item.to_dict() for item in await call(gateway.queue, coord)]

    @app.post("/api/groups/{coord}/queue/play", status_code=204)
    async def play_from_queue(coord: str, body: QueueIndexBody) -> None:
        await command(gateway.play_from_queue, coord, body.index)

    @app.post("/api/groups/{coord}/queue/move", status_code=204)
    async def move_in_queue(coord: str, body: QueueMoveBody) -> None:
        await command(gateway.move_in_queue, coord, body.index, body.new_index)

    @app.delete("/api/groups/{coord}/queue/{index}", status_code=204)
    async def remove_from_queue(coord: str, index: Annotated[int, Path(ge=0)]) -> None:
        await command(gateway.remove_from_queue, coord, index)

    @app.delete("/api/groups/{coord}/queue", status_code=204)
    async def clear_queue(coord: str) -> None:
        await command(gateway.clear_queue, coord)

    # -- the SPA -----------------------------------------------------------

    # The router's default, not a mount at "/": it answers only what no route matched, so the API
    # keeps its 405s and trailing-slash redirects.
    if os.path.isdir(settings.static_dir):
        app.router.default = SpaFiles(directory=settings.static_dir)
    else:
        _LOG.warning("no SPA at %s: serving the API only", os.path.abspath(settings.static_dir))

    return app


class SpaFiles(StaticFiles):
    """The built SPA: a file as itself, any other page path as index.html (the SPA routes by hash).

    Paths under /api and /ws are never pages: they stay a 404.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path.split(os.sep, 1)[0] in ("api", "ws"):
            raise HTTPException(status_code=404)
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code != 404:
                raise
        index = await super().get_response("index.html", scope)
        index.headers["Cache-Control"] = "no-cache"  # a redeploy renames the assets it names
        return index


async def _push(
    websocket: WebSocket, first: dict[str, Any] | None, queue: asyncio.Queue[dict[str, Any]]
) -> None:
    """Send `first` (if any), then every message from `queue`, until the client is gone; a ping
    whenever nothing has been sent for WS_PING_S."""
    with contextlib.suppress(WebSocketDisconnect):
        message = first
        while True:
            if message is not None:
                await websocket.send_json(message)
            try:
                message = await asyncio.wait_for(queue.get(), WS_PING_S)
            except TimeoutError:
                message = {"type": "ping"}
