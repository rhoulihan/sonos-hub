import asyncio
import contextlib
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Path, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from sonos_hub import __version__, art_proxy, discovery, tempo
from sonos_hub.art_proxy import ArtNotAllowed, ArtProxy, ArtUnavailable
from sonos_hub.config import Settings
from sonos_hub.discovery import SpeakerInfo
from sonos_hub.gateway import (
    ALARM_TIME,
    LINE_IN_LEVELS,
    NAME_MAX,
    SETTING_RANGES,
    SLEEP_MINUTES,
    CannotPair,
    InvalidAlarm,
    NotSupported,
    PartlyRenamed,
    PlayMode,
    SonosGateway,
    SpeakerError,
    SpeakerUnreachable,
    StillAdding,
    UnknownItem,
    UnknownRoom,
)
from sonos_hub.guard import HostOriginGuard
from sonos_hub.model import WEEK, Alarm, AlarmSource, Day, Repeat, SpotifyItem, Station
from sonos_hub.spotify_auth import SpotifyAuth, SpotifySignIn, http_client
from sonos_hub.spotify_errors import (
    SpotifyBusy,
    SpotifyError,
    SpotifyForbidden,
    SpotifyLikedEmpty,
    SpotifyLoginError,
    SpotifyNotConfigured,
    SpotifyNotConnected,
)
from sonos_hub.spotify_library import (
    LIKED_SONGS,
    Page,
    SpotifyLibrary,
    SpotifyReader,
    merge_recent,
)
from sonos_hub.state_hub import StateHub
from sonos_hub.store import Store
from sonos_hub.tempo import (
    TEMPO_LOOKUP,
    DeezerTempo,
    NoTrack,
    TempoLookup,
    TempoService,
    tempo_lookup_on,
)

_LOG = logging.getLogger(__name__)

DiscoverSpeakers = Callable[[str], list[SpeakerInfo]]  # subnet -> the speakers found on it

WS_PING_S = 20  # /ws sends {"type": "ping"} after this many seconds without a message
ART_URL_MAX = 2000  # characters in GET /api/art's `u`
# GET /api/art's headers: the browser may keep the image as long as the hub does, never runs it
# as a page of the hub's (an SVG logo opened on its own could otherwise run its scripts), and
# gives it to the hub's own pages only (another site's <img> of it sends no Origin to check).
_ART_HEADERS = {
    "Cache-Control": f"max-age={art_proxy.CACHE_S}",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class _Body(BaseModel):
    model_config = ConfigDict(strict=True)  # JSON types only: "50" is not a volume


class VolumeBody(_Body):
    volume: int = Field(ge=0, le=100)


class MuteBody(_Body):
    muted: bool


class JoinBody(_Body):
    coordinator: str  # the uuid of the group's coordinator


def _no_control_characters(name: str) -> str:
    """Control characters (tabs, line breaks, ...) are refused, as a 422 of their own type. Half a
    surrogate pair, no character at all, never comes here: pydantic refuses it."""
    if any(unicodedata.category(c) == "Cc" for c in name):
        raise PydanticCustomError("control_characters", "must not hold control characters")
    return name


# A name as the Sonos app shows it: a room's, or a line-in's. Trimmed, 1 to 30 characters.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_MAX),
    AfterValidator(_no_control_characters),
]


class RoomNameBody(_Body):
    name: Name


def _range(low_high: tuple[int, int]) -> Any:
    low, high = low_high
    return Field(ge=low, le=high)


def _not_null(value: object) -> object:
    """For a PATCH field that has no null: one sent is refused (one left out is no change)."""
    if value is None:
        raise PydanticCustomError("not_null", "must not be null")
    return value


class _Patch(_Body):
    """A PATCH body: any of its fields, and no others. A field left out is left as it is."""

    model_config = ConfigDict(strict=True, extra="forbid")


class LineInPatch(_Patch):
    name: Name | None = None
    level: Annotated[int, _range(LINE_IN_LEVELS)] | None = None
    # A room's uuid, or null: no autoplay.
    autoplay_room_uuid: Annotated[str, StringConstraints(pattern=r"^RINCON_[0-9A-F]+$")] | None = (
        None
    )
    autoplay_volume: Annotated[int, Field(ge=0, le=100)] | None = None  # null: left as it is
    autoplay_include_linked: bool | None = None

    _no_null = field_validator("name", "level", "autoplay_include_linked")(_not_null)


class RoomSettingsPatch(_Patch):
    bass: Annotated[int, _range(SETTING_RANGES["bass"])] | None = None
    treble: Annotated[int, _range(SETTING_RANGES["treble"])] | None = None
    loudness: bool | None = None
    balance: Annotated[int, _range(SETTING_RANGES["balance"])] | None = None
    status_light: bool | None = None
    buttons_locked: bool | None = None
    line_in: LineInPatch | None = None

    _no_null = field_validator(
        "bass", "treble", "loudness", "balance", "status_light", "buttons_locked", "line_in"
    )(_not_null)


class PlayModeBody(_Body):
    shuffle: bool
    repeat: Repeat


class CrossfadeBody(_Body):
    on: bool


class SleepBody(_Body):
    minutes: Annotated[int, _range(SLEEP_MINUTES)] | None  # required: null cancels the timer


class PairBody(_Body):
    """Two rooms to make one stereo pair: `left` plays the left channel and names the pair."""

    left: str
    right: str

    @model_validator(mode="after")
    def _two_rooms(self) -> "PairBody":
        if self.left == self.right:
            raise PydanticCustomError("same_room", "left and right must be two rooms")
        return self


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


BEAT_WITHIN_S = 86_400  # a tapped beat further than this from the hub's clock is no tap's


class BeatBody(_Body):
    """A tempo tapped on the TAP key, and when a beat fell, by the hub's clock (Unix seconds: the
    client counts from the hub's time on the state message it has)."""

    bpm: float = Field(ge=40, le=250, allow_inf_nan=False)
    beat_epoch: float = Field(allow_inf_nan=False)

    @field_validator("beat_epoch")
    @classmethod
    def _about_now(cls, value: float) -> float:
        if abs(value - time.time()) > BEAT_WITHIN_S:
            raise PydanticCustomError("beat_epoch", "must be within a day of now")
        return value


class HubSettingsPatch(_Patch):
    tempo_lookup: bool | None = None  # look up song tempos on Deezer (sends title and artist)

    _no_null = field_validator("tempo_lookup")(_not_null)


class SpotifyPasteBody(_Body):
    pasted: str  # the address Spotify sent the browser to, or the code in it


# A Spotify URI the hub keeps a play of for Recent (with the title the client sent), and its kind.
_KEPT_PLAY = re.compile(r"spotify:(playlist|album|track):[0-9A-Za-z]+")


# A Spotify tile's title and subtitle, kept with a play: trimmed, 200 characters at most.
TileTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
TileSubtitle = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class SpotifyPlayBody(_Body):
    """A Spotify URI to play, or "liked" for Liked Songs. The tile's title, subtitle and art,
    if sent, are kept with the play for Recent: the title and subtitle trimmed, a blank title
    refused and a blank subtitle none."""

    uri: str = Field(min_length=1, max_length=200)
    mode: PlayMode = "replace"
    title: TileTitle | None = None
    subtitle: TileSubtitle | None = None
    art_url: str | None = Field(default=None, max_length=1000)  # an <img src> in the UI

    @field_validator("subtitle")
    @classmethod
    def _blank_is_none(cls, subtitle: str | None) -> str | None:
        return subtitle or None

    @field_validator("art_url")
    @classmethod
    def _https_url(cls, url: str | None) -> str | None:
        """An https:// URL, taken as given: whitespace anywhere is refused."""
        if url is not None and (any(c.isspace() for c in url) or not url.startswith("https://")):
            raise ValueError("must be an https:// URL")
        return url

    def played(self) -> SpotifyItem | None:
        """What Recent lists for this play once it has started: Liked Songs, or the playlist,
        album or track by the title sent; None for anything else."""
        if self.uri == "liked":
            return LIKED_SONGS
        kept = _KEPT_PLAY.fullmatch(self.uri)
        if kept is None or self.title is None:
            return None
        return SpotifyItem(self.uri, kept[1], self.title, self.subtitle, self.art_url)


# -- an alarm, as the client sends one -------------------------------------------------------------

AlarmTime = Annotated[str, StringConstraints(pattern=f"^{ALARM_TIME.pattern}$")]  # "HH:MM"
AlarmId = Annotated[int, Path(ge=0, le=2**32 - 1)]  # the speakers' ui4


class ChimeSource(_Body):
    kind: Literal["chime"]


class QueueSource(_Body):
    kind: Literal["queue"]  # the alarm's room's own queue


class FavoriteSource(_Body):
    kind: Literal["favorite"]
    id: str = Field(min_length=1)  # a Sonos favorite's item id, e.g. "FV:2/3"


class StationSource(_Body):
    kind: Literal["station"]
    id: int  # one of the hub's radio stations


class OtherSource(_Body):
    kind: Literal["other"]  # the source the alarm has, kept as it is (a change only)


AlarmSourceBody = Annotated[
    ChimeSource | QueueSource | FavoriteSource | StationSource | OtherSource,
    Field(discriminator="kind"),
]


class AlarmBody(_Body):
    """An alarm to save. GET's alarm may be sent back as it is: its id, its source's title, and
    anything else no field here names, are ignored."""

    room_uuid: str = Field(min_length=1)
    start: AlarmTime
    days: list[Day]  # any order, each once; none: it goes off once
    volume: int = Field(ge=0, le=100)
    source: AlarmSourceBody
    enabled: bool = True
    include_linked: bool = False
    duration: AlarmTime | None = None  # None: it plays until stopped

    @field_validator("days")
    @classmethod
    def _each_day_once(cls, days: list[Day]) -> list[Day]:
        if len(set(days)) != len(days):
            raise PydanticCustomError("duplicate_days", "each day may be given once")
        return days


class AlarmSwitchPatch(_Patch):
    """An alarm turned on or off: `enabled` is required, and the only change it takes."""

    enabled: bool


SpotifyOffset = Annotated[int, Query(ge=0, le=100_000)]  # Spotify pages no further
SpotifyQuery = Annotated[str, Query(min_length=1, max_length=100, pattern=r"\S")]


async def gateway_error(request: Request, exc: Exception) -> JSONResponse:
    """The gateway's errors as JSON: 503 names the unreachable room, or the room still adding
    Spotify music it took (`still_adding`: not offline), 502 the room whose reply couldn't be read
    or that a rename left partly renamed, 404 the kind of unknown id, a 409 for a pairing gives
    its reason, a sentence for the user, and an alarm the hub won't save is a 422 on the field
    that is wrong."""
    match exc:
        case InvalidAlarm(field=field, kind=kind):  # as FastAPI's own 422 has it
            detail = [{"loc": ["body", field], "msg": str(exc), "type": kind}]
            return JSONResponse({"detail": detail}, status_code=422)
        case SpeakerUnreachable(room_name=room):
            return JSONResponse({"error": "unreachable", "room": room}, status_code=503)
        case StillAdding(room_name=room):
            return JSONResponse({"error": "still_adding", "room": room}, status_code=503)
        case PartlyRenamed(room_name=room):
            return JSONResponse({"error": "partly_renamed", "room": room}, status_code=502)
        case SpeakerError(room_name=room):
            return JSONResponse({"error": "speaker_error", "room": room}, status_code=502)
        case UnknownRoom():
            return JSONResponse({"error": "unknown_room"}, status_code=404)
        case UnknownItem():
            return JSONResponse({"error": "unknown_item"}, status_code=404)
        case CannotPair(reason=reason):
            return JSONResponse({"error": "cannot_pair", "reason": reason}, status_code=409)
        case NotSupported():
            return JSONResponse({"error": "not_supported"}, status_code=409)
    raise exc


async def spotify_error(request: Request, exc: Exception) -> JSONResponse:
    """Spotify's errors as codes, and a failed sign-in with its reason for the user. No other
    message is sent: none holds a secret, but the code says all the client needs."""
    match exc:
        case SpotifyLoginError(reason=reason):
            return JSONResponse({"error": "spotify_login", "reason": reason}, status_code=422)
        case SpotifyNotConfigured():
            return JSONResponse({"error": "spotify_not_configured"}, status_code=409)
        case SpotifyNotConnected():
            return JSONResponse({"error": "spotify_not_connected"}, status_code=409)
        case SpotifyForbidden():
            return JSONResponse({"error": "spotify_forbidden"}, status_code=409)
        case SpotifyLikedEmpty():
            return JSONResponse({"error": "spotify_liked_empty"}, status_code=409)
        case SpotifyBusy():
            return JSONResponse({"error": "spotify_busy"}, status_code=503)
        case SpotifyError():
            return JSONResponse({"error": "spotify_error"}, status_code=502)
    raise exc


async def no_track(request: Request, exc: Exception) -> JSONResponse:
    """A tapped beat for a group whose track has no URI: there is no track for it to hold for."""
    return JSONResponse({"error": "no_track"}, status_code=409)


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's 422, without each error's `input` and `ctx`: they echo what was sent, and a
    pasted address holds a sign-in code."""
    detail = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
    return JSONResponse({"detail": jsonable_encoder(detail)}, status_code=422)


class GroupRequests:
    """Per group, by its coordinator's uuid: how many requests have changed its source, queue or
    rooms, and the lock each such request and each of Liked Songs' background adds holds. Only
    groups of known rooms are kept."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def bump(self, key: str) -> int:
        self._counts[key] = self._counts.get(key, 0) + 1
        return self._counts[key]

    def count(self, key: str) -> int:
        return self._counts.get(key, 0)

    def lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    def keys(self) -> set[str]:
        return {*self._counts, *self._locks}


def _page(page: Page) -> dict[str, Any]:
    return {"items": [item.to_dict() for item in page["items"]], "next_offset": page["next_offset"]}


def create_app(
    gateway: SonosGateway,
    store: Store,
    settings: Settings,
    discover_speakers: DiscoverSpeakers | None = None,
    spotify_auth: SpotifySignIn | None = None,
    spotify_library: SpotifyReader | None = None,
    art_http: httpx.Client | None = None,
    tempo_lookup: TempoLookup | None = None,
) -> FastAPI:
    """The hub's API and SPA. `discover_speakers` runs POST /api/discover's search; by default
    sonos_hub.discovery.discover (multicast, then a subnet scan).

    `spotify_auth` and `spotify_library` are given together or not at all. By default they are
    the real ones, for settings.spotify_client_id, on an HTTP client of their own that is closed
    at shutdown.

    `art_http` is the client GET /api/art fetches with; by default art_proxy.http_client(), closed
    at shutdown.

    `tempo_lookup` looks songs' tempos up for the TempoService; by default Deezer's, on
    tempo.http_client(), closed at shutdown.
    """
    if (spotify_auth is None) != (spotify_library is None):
        raise ValueError("give both spotify_auth and spotify_library, or neither")
    spotify_http = None
    if spotify_auth is None or spotify_library is None:
        spotify_http = http_client()
        spotify_auth = SpotifyAuth(store, settings.spotify_client_id, spotify_http)
        spotify_library = SpotifyLibrary(spotify_auth, spotify_http)
    auth, library = spotify_auth, spotify_library
    own_art_http = art_http is None
    art_client = art_proxy.http_client() if art_http is None else art_http
    tempo_http = None
    if tempo_lookup is None:
        tempo_http = tempo.http_client()
        tempo_lookup = DeezerTempo(tempo_http).lookup
    tempos = TempoService(
        store, tempo_lookup, lambda: tempo_lookup_on(store), lambda: hub().notify()
    )
    # Liked Songs are queued after their 204, one add at a time, until done, a newer request
    # changes the group's source, queue or rooms, the group changes some other way, or the hub
    # shuts down. Such requests and each add hold the group's lock, so no liked song lands after
    # a newer request.
    background: set[asyncio.Task[None]] = set()
    requests = GroupRequests()
    stopping = threading.Event()  # set at shutdown

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        hub = StateHub(gateway, asyncio.get_running_loop(), annotate=tempos.annotate)
        app.state.hub = hub
        try:
            await hub.start()
            yield
        finally:
            stopping.set()
            # Each run stops before its next add: this waits for the adds in flight only.
            await asyncio.gather(*background, return_exceptions=True)
            await hub.stop()
            await run_in_threadpool(tempos.close)
            await run_in_threadpool(gateway.close)
            if tempo_http is not None:
                await run_in_threadpool(tempo_http.close)
            if spotify_http is not None:
                await run_in_threadpool(spotify_http.close)
            if own_art_http:
                await run_in_threadpool(art_client.close)
            store.close()

    app = FastAPI(title="Sonos Hub", version=__version__, lifespan=lifespan)
    app.add_middleware(
        HostOriginGuard, allowed_hosts=settings.allowed_hosts, origin_checked_paths=("/api/art",)
    )
    app.state.gateway = gateway
    app.state.store = store
    app.state.settings = settings
    app.state.group_requests = requests
    app.state.tempo = tempos
    app.add_exception_handler(RequestValidationError, validation_error)
    for error in (
        SpeakerUnreachable,
        StillAdding,
        SpeakerError,
        UnknownRoom,
        UnknownItem,
        NotSupported,
        InvalidAlarm,
    ):
        app.add_exception_handler(error, gateway_error)
    app.add_exception_handler(SpotifyError, spotify_error)  # and every kind of it
    app.add_exception_handler(NoTrack, no_track)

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

    async def command[T](action: Callable[..., T], *args: object) -> T:
        """Run a gateway command, then refresh, so the state is current even if no event comes;
        what it returned.

        The command has reached the speaker by then: a refresh that fails does not undo its 204.
        """
        result = await call(action, *args)
        await refresh("a command")
        return result

    def leader(uuid: str) -> str:
        """The coordinator of room `uuid`'s group as the latest state has it; else `uuid`."""
        return next((g.coordinator_uuid for g in hub().state.groups if uuid in g.room_uuids), uuid)

    async def group_key(uuid: str) -> str:
        """The key of room `uuid`'s group in `requests`: its coordinator, as the latest state
        has it (read first if there is none yet). UnknownRoom if the state has no such room."""
        if not hub().ready:
            await refresh("a request before the first reading")
        if uuid not in hub().state.rooms:
            raise UnknownRoom(uuid)
        return leader(uuid)

    async def source_command(
        action: Callable[..., None], coord: str, *args: object
    ) -> tuple[str, int]:
        """`command` for one that changes the group's source or queue: counted for the group,
        which stops Liked Songs being queued for it, and sent once their add in flight is done.
        The group's key and new count."""
        key = await group_key(coord)
        generation = requests.bump(key)
        async with requests.lock(key):
            await command(action, coord, *args)
        return key, generation

    async def regroup_command[T](keys: Iterable[str], action: Callable[..., T], *args: object) -> T:
        """`command` for one that changes groups: counted for each group of `keys` it touches,
        and sent once the adds in flight for Liked Songs being queued for them are done. The
        locks are taken in one order, so two such commands can't wait on each other."""
        keys = sorted(set(keys))
        for key in keys:
            requests.bump(key)
        async with contextlib.AsyncExitStack() as locked:
            for key in keys:
                await locked.enter_async_context(requests.lock(key))
            return await command(action, *args)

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

    # -- art -----------------------------------------------------------------

    art = ArtProxy(
        art_client,
        lambda: {room.ip for room in hub().state.rooms.values()},
        lambda: art_proxy.station_hosts(s.logo_url for s in store.stations()),
    )

    @app.get("/api/art", response_model=None)
    def art_pass_through(
        u: Annotated[str, Query(min_length=1, max_length=ART_URL_MAX)],
    ) -> Response:
        """The image at `u`, fetched by the hub so the display's canvas may read it (and an https
        page may show http art): a known speaker's art, Spotify's, or from a saved station logo's
        host (see art_proxy). 403 art_not_allowed for any other URL; 502 art_unavailable if it
        can't be had. A plain `def`: the fetch may take TIMEOUT_S, in the threadpool."""
        try:
            body, content_type = art.fetch(u)
        except ArtNotAllowed:
            return JSONResponse({"error": "art_not_allowed"}, status_code=403)
        except ArtUnavailable:
            return JSONResponse({"error": "art_unavailable"}, status_code=502)
        return Response(body, media_type=content_type, headers=_ART_HEADERS)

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

    # Play modes and the sleep timer change how the group plays, not what: they neither wait for
    # nor stop Liked Songs being queued.

    @app.post("/api/groups/{coord}/playmode", status_code=204)
    async def set_play_mode(coord: str, body: PlayModeBody) -> None:
        """Shuffle and repeat, both at once: the speakers keep them as one play mode. A stream
        has neither: 409."""
        await command(gateway.set_play_mode, coord, body.shuffle, body.repeat)

    @app.post("/api/groups/{coord}/crossfade", status_code=204)
    async def set_crossfade(coord: str, body: CrossfadeBody) -> None:
        await command(gateway.set_crossfade, coord, body.on)

    @app.post("/api/groups/{coord}/sleep", status_code=204)
    async def set_sleep_timer(coord: str, body: SleepBody) -> None:
        """Start the sleep timer, `minutes` from now in place of any running; null cancels it."""
        await command(gateway.set_sleep_timer, coord, body.minutes)

    # -- song tempo: the TAP key, and the hub's settings ---------------------------------------

    @app.post("/api/groups/{coord}/beat", status_code=204)
    async def tap_beat(coord: str, body: BeatBody) -> None:
        """The TAP key's tempo and beat for the group of room `coord`: every screen follows the
        beat until the track changes, pauses or is sought (TempoService.tap). 409 no_track if the
        group's track has no URI."""
        key = await group_key(coord)
        await run_in_threadpool(tempos.tap, key, body.bpm, body.beat_epoch)
        await refresh("a tapped beat")

    @app.get("/api/settings")
    def hub_settings() -> dict[str, Any]:
        """The hub's own settings: `tempo_lookup`, whether song tempos are looked up on Deezer;
        and, read only (SONOS_HUB_SECURE_URL), `secure_url`, the hub's https address or null."""
        return {"tempo_lookup": tempo_lookup_on(store), "secure_url": settings.secure_url}

    @app.patch("/api/settings", status_code=204)
    async def update_hub_settings(body: HubSettingsPatch) -> None:
        if body.tempo_lookup is not None:
            value = "true" if body.tempo_lookup else "false"
            await run_in_threadpool(store.set_setting, TEMPO_LOOKUP, value)
        await refresh("a settings change")  # the tempos come or go with the setting

    # -- room commands -----------------------------------------------------

    @app.post("/api/rooms/{uuid}/volume", status_code=204)
    async def set_volume(uuid: str, body: VolumeBody) -> None:
        await command(gateway.set_volume, uuid, body.volume)

    @app.post("/api/rooms/{uuid}/mute", status_code=204)
    async def set_mute(uuid: str, body: MuteBody) -> None:
        await command(gateway.set_mute, uuid, body.muted)

    @app.post("/api/rooms/{uuid}/name", status_code=204)
    async def rename_room(uuid: str, body: RoomNameBody) -> None:
        """Rename the room on its speakers, then in the store's cache of them. It changes no
        group's music, so it neither waits for nor stops Liked Songs being queued."""
        room = hub().state.rooms.get(uuid)
        try:
            await run_in_threadpool(gateway.rename_room, uuid, body.name)
        except Exception:
            # Some speakers may have the name after all, or one is down: show them as they are.
            await refresh("a failed rename")
            raise
        speakers = room.member_uuids if room is not None else (uuid,)
        await run_in_threadpool(store.rename_speakers, speakers, body.name)
        await refresh("a rename")

    @app.get("/api/rooms/{uuid}/settings")
    async def room_settings(uuid: str) -> dict[str, Any]:
        """The room's settings, read from its speaker now: the state doesn't hold them."""
        return (await call(gateway.room_settings, uuid)).to_dict()

    @app.patch("/api/rooms/{uuid}/settings", status_code=204)
    async def update_room_settings(uuid: str, body: RoomSettingsPatch) -> None:
        """Change any of the room's settings on its speakers. They change no group's music, so it
        neither waits for nor stops Liked Songs being queued."""
        await call(gateway.update_room_settings, uuid, body.model_dump(exclude_unset=True))

    @app.post("/api/rooms/{uuid}/join", status_code=204)
    async def join(uuid: str, body: JoinBody) -> None:
        groups = [await group_key(uuid), await group_key(body.coordinator)]
        await regroup_command(groups, gateway.join, uuid, body.coordinator)

    @app.post("/api/rooms/{uuid}/unjoin", status_code=204)
    async def unjoin(uuid: str) -> None:
        await regroup_command([await group_key(uuid)], gateway.unjoin, uuid)

    # -- stereo pairs: they change groups, so they are counted as join and unjoin are ---------

    @app.post("/api/pairs", status_code=204)
    async def create_stereo_pair(body: PairBody) -> None:
        """Make two rooms one stereo pair, named after the left one. Rooms that can't pair (of
        another model, offline, grouped or paired already): 409 with the reason. The right
        room's name is kept, for the separation to give back."""
        groups = [await group_key(body.left), await group_key(body.right)]
        name = hub().state.rooms[body.right].name
        await regroup_command(groups, gateway.create_stereo_pair, body.left, body.right)
        await run_in_threadpool(store.remember_pair_name, body.right, name)

    @app.delete("/api/pairs/{uuid}")
    async def separate_stereo_pair(uuid: str) -> dict[str, Any]:
        """Make a stereo pair two rooms again; a room that is no pair: 409 with the reason. The
        right speaker gets its name before the pair back if it is left with the pair's. The reply
        is the Separated: the right room's uuid and name, and `same_name` if renaming it failed,
        so the two rooms have one name.

        The remembered name is forgotten only once the right speaker has a name of its own: kept
        while it has the pair's (same_name) or its name couldn't be read."""
        key = await group_key(uuid)
        names = await run_in_threadpool(store.pair_names)
        separated = await regroup_command([key], gateway.separate_stereo_pair, uuid, names)
        if separated.room is not None and separated.name is not None:
            if not separated.same_name:
                await run_in_threadpool(store.forget_pair_name, separated.room)
            await run_in_threadpool(store.rename_speakers, [separated.room], separated.name)
        return separated.to_dict()

    @app.post("/api/party", status_code=204)
    async def party() -> None:
        if not hub().ready:
            await refresh("a request before the first reading")
        await regroup_command((g.coordinator_uuid for g in hub().state.groups), gateway.party)

    # -- favorites and radio stations --------------------------------------

    @app.get("/api/favorites")
    async def favorites() -> list[dict[str, Any]]:
        return [f.to_dict() for f in await call(gateway.favorites)]

    @app.post("/api/groups/{coord}/favorite", status_code=204)
    async def play_favorite(coord: str, body: FavoriteBody) -> None:
        await source_command(gateway.play_favorite, coord, body.id)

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
        await source_command(gateway.play_uri, coord, st.url, st.name, True)

    # -- alarms: the speakers keep them, and play them whether the hub runs or not ------------
    # They are no part of the state, and change no group's music: no refresh, no Liked Songs
    # stopped or waited for.

    @app.get("/api/alarms")
    async def alarms() -> dict[str, Any]:
        """{alarms, unreadable}: every alarm the hub can read, as the speakers have it now, and
        how many it can't (left out; PUT and DELETE take one for an unknown id). One that plays
        a hub station's stream shows as that station; one whose station is gone, as "other"."""
        found = await call(gateway.alarms)
        stations = await run_in_threadpool(store.stations)
        return {
            "alarms": [_alarm_json(alarm, stations) for alarm in found.alarms],
            "unreadable": found.unreadable,
        }

    @app.post("/api/alarms", status_code=201)
    async def add_alarm(body: AlarmBody) -> dict[str, int]:
        alarm = await run_in_threadpool(_alarm, None, body)
        return {"id": await call(gateway.save_alarm, alarm)}

    @app.put("/api/alarms/{alarm_id}", status_code=204)
    async def update_alarm(alarm_id: AlarmId, body: AlarmBody) -> None:
        alarm = await run_in_threadpool(_alarm, alarm_id, body)
        await call(gateway.save_alarm, alarm)

    @app.patch("/api/alarms/{alarm_id}", status_code=204)
    async def switch_alarm(alarm_id: AlarmId, body: AlarmSwitchPatch) -> None:
        """Turn an alarm on or off, and nothing else: the speakers' own alarm is changed, so
        what the Sonos app changed meanwhile stays."""
        await call(gateway.set_alarm_enabled, alarm_id, body.enabled)

    @app.delete("/api/alarms/{alarm_id}", status_code=204)
    async def delete_alarm(alarm_id: AlarmId) -> None:
        await call(gateway.delete_alarm, alarm_id)

    def _alarm(alarm_id: int | None, body: AlarmBody) -> Alarm:
        """The Alarm `body` asks for, a station as its stream; InvalidAlarm for a station the
        hub doesn't have."""
        match body.source:
            case StationSource(id=station_id):
                found = next((s for s in store.stations() if s.id == station_id), None)
                if found is None:
                    raise InvalidAlarm(
                        "source", "unknown_station", f"no radio station {station_id}"
                    )
                source = AlarmSource("stream", uri=found.url, title=found.name)
            case FavoriteSource(id=favorite_id):
                source = AlarmSource("favorite", favorite_id)
            case _:
                source = AlarmSource(body.source.kind)
        return Alarm(
            alarm_id,
            body.room_uuid,
            body.start,
            tuple(day for day in WEEK if day in body.days),
            body.enabled,
            body.volume,
            body.include_linked,
            source,
            body.duration,
        )

    # -- the queue of the room's group -------------------------------------

    @app.get("/api/groups/{coord}/queue")
    async def queue(coord: str) -> list[dict[str, Any]]:
        return [item.to_dict() for item in await call(gateway.queue, coord)]

    @app.post("/api/groups/{coord}/queue/play", status_code=204)
    async def play_from_queue(coord: str, body: QueueIndexBody) -> None:
        await source_command(gateway.play_from_queue, coord, body.index)

    @app.post("/api/groups/{coord}/queue/move", status_code=204)
    async def move_in_queue(coord: str, body: QueueMoveBody) -> None:
        await command(gateway.move_in_queue, coord, body.index, body.new_index)

    @app.delete("/api/groups/{coord}/queue/{index}", status_code=204)
    async def remove_from_queue(coord: str, index: Annotated[int, Path(ge=0)]) -> None:
        await command(gateway.remove_from_queue, coord, index)

    @app.delete("/api/groups/{coord}/queue", status_code=204)
    async def clear_queue(coord: str) -> None:
        await source_command(gateway.clear_queue, coord)

    # -- Spotify -------------------------------------------------------------
    # The sign-in and the library call Spotify, for up to ~15 s, and the store: plain `def`
    # routes, so they run in the threadpool, never on the event loop.

    @app.get("/api/spotify/status")
    def spotify_status() -> dict[str, Any]:
        return auth.status()

    @app.post("/api/spotify/login")
    def spotify_login() -> dict[str, str]:
        return {"url": auth.begin()}

    @app.post("/api/spotify/complete")
    def spotify_complete(body: SpotifyPasteBody) -> dict[str, str]:
        """Finish a sign-in, and forget what the hub played: it may be another account's, as
        after a Reconnect, or after Spotify ended the last sign-in. A failed one forgets nothing."""
        display_name = auth.complete(body.pasted)
        store.forget_spotify_history()
        return {"display_name": display_name}

    @app.post("/api/spotify/logout", status_code=204)
    def spotify_logout() -> None:
        """Sign out, and forget what the hub played: the next account's Recent isn't this one's."""
        auth.logout()
        store.forget_spotify_history()

    @app.get("/api/spotify/recent")
    def spotify_recent() -> dict[str, Any]:
        """Spotify's recently played, with what the hub played, which Spotify may not list."""
        items = merge_recent(library.recent(), store.spotify_history())
        return _page({"items": items, "next_offset": None})

    @app.get("/api/spotify/playlists")
    def spotify_playlists(offset: SpotifyOffset = 0) -> dict[str, Any]:
        return _page(library.playlists(offset))

    @app.get("/api/spotify/albums")
    def spotify_albums(offset: SpotifyOffset = 0) -> dict[str, Any]:
        return _page(library.albums(offset))

    @app.get("/api/spotify/liked")
    def spotify_liked(offset: SpotifyOffset = 0) -> dict[str, Any]:
        return _page(library.liked(offset))

    @app.get("/api/spotify/search")
    def spotify_search(q: SpotifyQuery) -> dict[str, list[dict[str, Any]]]:
        found = library.search(q.strip())
        return {kind: [item.to_dict() for item in items] for kind, items in found.items()}

    @app.post("/api/groups/{coord}/spotify", status_code=204)
    async def play_spotify(coord: str, body: SpotifyPlayBody) -> None:
        """Play a Spotify URI on the group, or Liked Songs (uri "liked"), which has no URI: its
        newest 100 songs that can play. Of those, `replace` plays the first before the 204 and
        queues the rest after it; `next` and `end` queue them all after it.

        A play that starts is kept for Recent (see SpotifyPlayBody.played); one that fails isn't."""
        if body.uri == "liked":
            await play_liked(coord, body.mode)
        else:
            await source_command(gateway.play_spotify, coord, [body.uri], body.mode)
        if (played := body.played()) is not None:
            try:
                await run_in_threadpool(store.remember_spotify_play, played, time.time())
            except sqlite3.Error as e:  # the music has started: only Recent misses it
                _LOG.warning("couldn't keep a Spotify play for Recent: %s", type(e).__name__)

    async def play_liked(coord: str, mode: PlayMode) -> None:
        """Liked Songs, for play_spotify: done once the first add has been made (`replace`) or
        the queueing has begun (`next`, `end`)."""
        await group_key(coord)  # an unknown room is a 404 before Spotify is asked
        uris = await run_in_threadpool(library.liked_uris)
        if not uris:
            raise SpotifyLikedEmpty
        if mode == "replace":
            group = await source_command(gateway.play_spotify, coord, uris[:1], "replace")
            queue_liked(coord, group, uris[1:], "end", len(uris), queued=1)
        else:
            key = await group_key(coord)
            coordinator = hub().state.rooms.get(key)
            if coordinator is not None and not coordinator.online:
                # What fails after the 204 can only be logged.
                raise SpeakerUnreachable(coordinator.name)
            group = key, requests.bump(key)
            queue_liked(coord, group, uris, mode, len(uris), queued=0)

    def queue_liked(
        coord: str,
        group: tuple[str, int],
        uris: list[str],
        mode: PlayMode,
        total: int,
        queued: int,
    ) -> None:
        """Queue `uris` (Liked Songs, `queued` of `total` already in) on the group in the
        background, one add at a time, while the hub isn't shutting down, the group's count of
        requests is still the one in `group` (its key and count) and room `coord` is still in
        that group. The outcome is logged, never raised.

        `next` adds the last first, each right after the current track, so they keep their order
        (unless the current track changes meanwhile; stopped early, the last ones are in). A song
        the speaker refuses is skipped."""
        key, generation = group

        def stop_reason() -> str | None:
            if stopping.is_set():
                return "shutting down"
            if requests.count(key) != generation:
                return "newer request"
            if leader(coord) != key:
                return "group changed"
            return None

        async def run() -> None:
            added = queued
            for uri in reversed(uris) if mode == "next" else uris:
                async with requests.lock(key):
                    if why := stop_reason():
                        _LOG.info(
                            "stopped queuing liked tracks: %s (%d of %d queued)", why, added, total
                        )
                        return
                    try:
                        added += await call(gateway.play_spotify, coord, [uri], mode)
                    except NotSupported:
                        continue
                    except Exception as e:  # noqa: BLE001
                        # A gateway's errors name rooms and counts, never a URI.
                        _LOG.warning(
                            "queueing liked tracks failed after %d of %d: %r", added, total, e
                        )
                        return
            _LOG.info("queued %d of %d liked tracks", added, total)

        task = asyncio.create_task(run())
        background.add(task)
        task.add_done_callback(background.discard)

    # -- the SPA -----------------------------------------------------------

    # The router's default, not a mount at "/": it answers only what no route matched, so the API
    # keeps its 405s and trailing-slash redirects.
    if os.path.isdir(settings.static_dir):
        app.router.default = SpaFiles(directory=settings.static_dir)
    else:
        _LOG.warning("no SPA at %s: serving the API only", os.path.abspath(settings.static_dir))

    return app


def _alarm_json(alarm: Alarm, stations: list[Station]) -> dict[str, Any]:
    """An alarm for the client: its source {kind, id, title}, a stream as the station that plays
    it (by its URL), or as "other" if none does."""
    kind, title = alarm.source.kind, alarm.source.title
    source_id: str | int | None = alarm.source.id
    if kind == "stream":
        station = next((s for s in stations if s.url == alarm.source.uri), None)
        if station is None:
            kind = "other"
        else:
            kind, source_id, title = "station", station.id, station.name
    return alarm.to_dict() | {"source": {"kind": kind, "id": source_id, "title": title}}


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
    whenever nothing has been sent for WS_PING_S. A state message goes with `now`, the hub's
    clock as it is sent, so the client can tell how old its reading is (Group.position_at)."""
    with contextlib.suppress(WebSocketDisconnect):
        message = first
        while True:
            if message is not None:
                if message["type"] == "state":
                    message = message | {"now": time.time()}  # the queued one is every client's
                await websocket.send_json(message)
            try:
                message = await asyncio.wait_for(queue.get(), WS_PING_S)
            except TimeoutError:
                message = {"type": "ping"}
