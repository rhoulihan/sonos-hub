# Sonos Hub — Plan 1: Hub Core + Remote MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A running hub on the mini PC that discovers the S1 speakers on demand, shows live room/group state in a phone/PC web remote, and controls transport, volume, grouping, Favorites, radio stations and the queue.

**Architecture:** FastAPI app wraps SoCo behind a `SonosGateway` protocol (real `SocoGateway`, test `FakeGateway`). A `StateHub` holds the current `SystemState`, refreshes it when SoCo UPnP events arrive (plus a 60 s reconcile), and pushes full snapshots to browsers over one WebSocket. A Svelte 5 SPA (built with Vite + legacy plugin) is served as static files by the same app. One Docker container, host networking, SQLite in a mounted volume.

**Tech Stack:** Python 3.12, uv, FastAPI, uvicorn, SoCo 0.32.x (threaded `soco.events`), sqlite3 (stdlib), pytest, httpx, ruff · Svelte 5, Vite, `@vitejs/plugin-legacy`, vitest, Playwright · Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-06-sonos-hub-design.md`

## Roadmap (separate plans, written after this one ships)

| Plan | Delivers |
|---|---|
| **1 (this)** | Hub core, discovery, live state, remote MVP (Favorites, radio, queue, grouping), deploy |
| 2 | Desired-state journal, reboot resume, scheduler (Patio 10:00/sunset, quiet hours), automations UI |
| 3 | Spotify OAuth + library/search browse + ShareLink playback (starts with the ShareLink spike) |
| 4 | PC agent (Windows, WASAPI loopback, multi-channel) + PC channels in the hub |
| 5 | Samsung TV dashboard `/tv` |

## Global Constraints

- Python `>=3.12`; container image `python:3.12-slim`. SoCo pinned `soco>=0.32,<0.33`.
- All speakers are Sonos **S1**; control is local SOAP on port 1400. No Sonos cloud.
- Rooms are keyed by **Sonos UUID** (e.g. `RINCON_000E58A1B2C301400`), never by IP. Stereo pairs and invisible members fold into one room.
- **Discovery is on demand only** (a "Discover speakers" action). No periodic background scans. Known speakers are cached in SQLite and used at startup.
- Discovery tries SoCo multicast first, then a TCP scan of `SONOS_SUBNET` (default `192.168.1.0/24`) on port 1400.
- LAN-only, no auth. Bind `0.0.0.0` on the host network. No secrets committed; env in `.env` (gitignored).
- Docker: `network_mode: host`, `restart: unless-stopped`, data volume `./data:/data`.
- HTTP port `SONOS_HUB_PORT` default **8080**; SoCo event listener port **1401** (fixed via `soco.config.EVENT_LISTENER_PORT`).
- Frontend build target: legacy plugin `targets: ['chrome >= 69']` (Samsung Tizen browser, Plan 5).
- **Public repo — no personal data in tracked files.** Real IPs, room names, subnet, host and SSH alias live only in the gitignored `.env` (`SONOS_HUB_SUBNET`, `SONOS_HUB_LIVE_ROOMS` comma-separated, `HUB_SSH`). Docs/tests use the placeholder home: `192.168.1.0/24`, rooms Living Room / Den / Kitchen / Patio, host `192.168.1.10`. Live tests read expected rooms/IPs from env and skip if unset. Any fixture captured from a real speaker must have serial numbers, MACs, UDN/RINCON ids and room names replaced with placeholders before commit.
- Speakers are in the owner's home: **live tests must be silent** — read-only, or write a value equal to the current one. Never start playback in an automated test.

## Review Focus

1. **A speaker goes offline mid-use** (unplugged, IP changed) → the command returns HTTP 503 `{"error":"unreachable","room":"<name>"}`; the snapshot marks that room `online: false`; nothing crashes. *(Tasks 6, 7)*
2. **Stereo pair / invisible member** → one room card, not two. *(Task 5)*
3. **Nothing playing / radio / line-in with sparse metadata** → `track` fields are `None`/empty, the card shows "Nothing playing" or the station name, no exception. *(Tasks 5, 10)*
4. **WebSocket drops** (phone sleeps, hub restarts) → client reconnects with backoff (1 s → max 10 s) and receives a full snapshot on reconnect. *(Tasks 7, 9)*
5. **A speaker answers Discover at a new IP** → same UUID row updated, no duplicate room. *(Tasks 3, 4)*

---

## File Structure

```
sonos/
  pyproject.toml                 uv project; ruff + pytest config
  .gitignore  .env.example
  Dockerfile  compose.yml
  src/sonos_hub/
    __init__.py
    config.py        Settings from env
    model.py         dataclasses: Track, Room, Group, SystemState, Favorite, QueueItem, Station
    gateway.py       SonosGateway Protocol + SpeakerUnreachable error
    fake_gateway.py  FakeGateway (in-memory, used by tests and SONOS_HUB_FAKE=1)
    soco_gateway.py  SocoGateway (real), build_state() pure function
    store.py         SQLite: speakers cache, radio stations
    discovery.py     discover(): multicast then subnet scan
    state_hub.py     StateHub: snapshot, refresh, subscribers, event wiring
    api.py           create_app(): REST + /ws + static
    main.py          wiring + uvicorn entrypoint
  tests/             pytest (unit) ; tests/live/ (marked `live`, silent)
  web/
    package.json vite.config.js index.html
    src/main.js App.svelte
    src/lib/api.js        REST client
    src/lib/live.svelte.js  WebSocket store with reconnect
    src/routes/Rooms.svelte RoomCard.svelte Picker.svelte Queue.svelte Settings.svelte
    src/lib/*.test.js     vitest
    e2e/smoke.spec.js     Playwright against FAKE mode
```

---

### Task 1: Project scaffold, config, health endpoint

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `src/sonos_hub/{__init__,config,api,main}.py`
- Test: `tests/test_health.py`

**Interfaces:**
- Produces: `Settings` (pydantic-settings, env prefix `SONOS_HUB_`): `port: int = 8080`, `subnet: str = "192.168.1.0/24"`, `db_path: str = "/data/hub.db"`, `fake: bool = False`, `event_port: int = 1401`, `static_dir: str = "web/dist"`.
- Produces: `create_app(gateway: SonosGateway, store: Store, settings: Settings) -> FastAPI` (Tasks 2/3 types; in Task 1 accept them as `Any` and tighten later).
- Produces: `GET /api/health` → `{"status":"ok","version":"0.1.0"}`.

- [ ] **Step 1:** `git init` in `~/GitHub/sonos`; `uv init --package --name sonos-hub`; add deps `fastapi uvicorn[standard] soco>=0.32,<0.33 pydantic-settings`; dev deps `pytest httpx ruff`. `.gitignore`: `.venv/ data/ .env web/node_modules/ web/dist/ __pycache__/`. Register pytest marker `live` and default `-m "not live"`.
- [ ] **Step 2: Write failing test**
```python
def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "0.1.0"}
```
(`client` fixture in `tests/conftest.py` builds `create_app(...)` with `fake=True` and a tmp `db_path`, wrapped in `fastapi.testclient.TestClient`.)
- [ ] **Step 3:** Run `uv run pytest tests/test_health.py -v` → FAIL (import error).
- [ ] **Step 4:** Implement `Settings`, `create_app`, `main.py` (`uv run sonos-hub` script → uvicorn on `settings.port`, host `0.0.0.0`).
- [ ] **Step 5:** Run → PASS. `uv run ruff check .` clean.
- [ ] **Step 6:** Commit `chore: scaffold sonos-hub with health endpoint` (include the spec + this plan in the first commit).

---

### Task 2: Domain model + gateway protocol + FakeGateway

**Files:**
- Create: `src/sonos_hub/model.py`, `src/sonos_hub/gateway.py`, `src/sonos_hub/fake_gateway.py`
- Test: `tests/test_fake_gateway.py`

**Interfaces:**
- Produces (frozen dataclasses, all with `to_dict()` → JSON-safe dict):
  - `Track(title: str|None, artist: str|None, album: str|None, art_url: str|None, uri: str|None, station: str|None)`
  - `Room(uuid: str, name: str, model: str, ip: str, volume: int, muted: bool, online: bool, member_uuids: tuple[str,...])` — `member_uuids` includes stereo-pair partners.
  - `Group(coordinator_uuid: str, room_uuids: tuple[str,...], transport: Literal["PLAYING","PAUSED_PLAYBACK","STOPPED","TRANSITIONING"], track: Track, group_volume: int)`
  - `SystemState(rooms: dict[str, Room], groups: tuple[Group,...])`
  - `Favorite(id: str, title: str, art_url: str|None)`, `QueueItem(index: int, title: str, artist: str|None, art_url: str|None)`, `Station(id: int, name: str, url: str, logo_url: str|None)`
- Produces: `class SpeakerUnreachable(Exception)` with `.room_name: str`.
- Produces: `SonosGateway` Protocol (all sync; API calls them via `run_in_threadpool`):
  `snapshot() -> SystemState`, `load(speakers: list[tuple[str,str]])` (uuid, ip), `play(coord)`, `pause(coord)`, `next(coord)`, `previous(coord)`, `set_volume(uuid, volume:int)`, `set_group_volume(coord, volume:int)`, `set_mute(uuid, muted:bool)`, `join(uuid, coord)`, `unjoin(uuid)`, `party()`, `favorites() -> list[Favorite]`, `play_favorite(coord, favorite_id)`, `play_uri(coord, uri, title, radio:bool)`, `queue(coord) -> list[QueueItem]`, `play_from_queue(coord, index)`, `remove_from_queue(coord, index)`, `move_in_queue(coord, index, new_index)`, `clear_queue(coord)`, `subscribe(on_change: Callable[[], None])`, `close()`.
- `FakeGateway(seed="home")` seeds the four real rooms from the spec's environment table (Living Room + Den + Kitchen grouped under Living Room; Patio alone), volumes 20, all STOPPED, 2 Favorites, empty queues. It mutates state in memory, calls `on_change` after every mutation, and raises `SpeakerUnreachable` for any uuid in `fake.offline: set[str]`.

- [ ] **Step 1: Write failing tests**
```python
def test_seed_has_four_rooms_two_groups():
    s = FakeGateway().snapshot()
    assert {r.name for r in s.rooms.values()} == {"Living Room","Den","Kitchen","Patio"}
    assert len(s.groups) == 2

def test_unjoin_creates_own_group_and_notifies():
    g = FakeGateway(); calls = []
    g.subscribe(lambda: calls.append(1))
    lounge = next(u for u,r in g.snapshot().rooms.items() if r.name == "Kitchen")
    g.unjoin(lounge)
    assert len(g.snapshot().groups) == 3 and calls == [1]

def test_volume_clamped_0_100():
    g = FakeGateway(); pool = _uuid(g, "Patio")
    g.set_volume(pool, 140)
    assert g.snapshot().rooms[pool].volume == 100

def test_offline_speaker_raises_with_room_name():
    g = FakeGateway(); pool = _uuid(g, "Patio"); g.offline.add(pool)
    with pytest.raises(SpeakerUnreachable) as e: g.play(pool)
    assert e.value.room_name == "Patio"

def test_party_puts_all_rooms_in_one_group():
    g = FakeGateway(); g.party()
    assert len(g.snapshot().groups) == 1
```
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement model, protocol, FakeGateway. Volume clamping lives in FakeGateway and SocoGateway both (0–100).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: domain model, gateway protocol, fake gateway`.

---

### Task 3: SQLite store (speakers cache + stations)

**Files:**
- Create: `src/sonos_hub/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Produces: `Store(path: str)` creating tables on open (`speakers(uuid TEXT PRIMARY KEY, ip TEXT, name TEXT, model TEXT, last_seen TEXT)`, `stations(id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, logo_url TEXT)`), WAL mode.
  Methods: `upsert_speaker(uuid, ip, name, model)`, `speakers() -> list[tuple[str,str]]` (uuid, ip), `add_station(name, url, logo_url=None) -> Station`, `stations() -> list[Station]`, `update_station(id, name, url, logo_url)`, `delete_station(id)`.

- [ ] **Step 1: Write failing tests**
```python
def test_upsert_same_uuid_new_ip_updates_not_duplicates(tmp_path):
    s = Store(str(tmp_path/"h.db"))
    s.upsert_speaker("RINCON_A", "192.168.1.21", "Living Room", "Play:3")
    s.upsert_speaker("RINCON_A", "192.168.1.99", "Living Room", "Play:3")
    assert s.speakers() == [("RINCON_A", "192.168.1.99")]

def test_station_crud(tmp_path):
    s = Store(str(tmp_path/"h.db"))
    st = s.add_station("Example FM", "http://example.com/stream")
    assert s.stations() == [st]
    s.delete_station(st.id)
    assert s.stations() == []

def test_survives_reopen(tmp_path):
    p = str(tmp_path/"h.db"); Store(p).add_station("A", "http://a")
    assert Store(p).stations()[0].name == "A"
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: sqlite store for speakers and stations`.

---

### Task 4: On-demand discovery + `POST /api/discover`

**Files:**
- Create: `src/sonos_hub/discovery.py`
- Modify: `src/sonos_hub/api.py`
- Test: `tests/test_discovery.py`, `tests/live/test_live_discovery.py`

**Interfaces:**
- Produces: `@dataclass SpeakerInfo(uuid, ip, name, model)`.
- Produces: `discover(subnet: str, multicast: Callable[[], list[SpeakerInfo]] = soco_multicast, probe: Callable[[str], SpeakerInfo|None] = probe_ip, timeout: float = 0.5) -> list[SpeakerInfo]` — multicast first; if it returns nothing, probe every host in `subnet` concurrently (ThreadPatioExecutor, 64 workers) with a TCP connect to :1400, then `probe_ip` fetches `http://<ip>:1400/xml/device_description.xml` and parses `UDN` (strip `uuid:`), `roomName`, `modelName`. Results deduped by uuid.
- Produces: `POST /api/discover` → runs `discover`, `store.upsert_speaker` each, `gateway.load(store.speakers())`, `hub.refresh()` (Task 7; until then call `gateway.snapshot()`), returns `{"found": [{"uuid","ip","name","model"}...]}`.

- [ ] **Step 1: Write failing tests**
```python
def test_multicast_results_used_without_scan():
    probed = []
    r = discover("192.168.1.0/30", multicast=lambda: [SpeakerInfo("U1","1.1.1.1","Patio","Connect:Amp")],
                 probe=lambda ip: probed.append(ip))
    assert [s.uuid for s in r] == ["U1"] and probed == []

def test_falls_back_to_subnet_scan_and_dedupes():
    hits = {"10.0.0.1": SpeakerInfo("U1","10.0.0.1","A","Play:3"),
            "10.0.0.2": SpeakerInfo("U1","10.0.0.2","A","Play:3")}
    r = discover("10.0.0.0/30", multicast=lambda: [], probe=hits.get)
    assert [s.uuid for s in r] == ["U1"]

def test_parse_device_description():  # fixture tests/fixtures/device_description_play3.xml (captured from 192.168.1.21)
    info = parse_device_description(FIXTURE, ip="192.168.1.21")
    assert info == SpeakerInfo("RINCON_000E58A1B2C301400", "192.168.1.21", "Living Room", "Sonos Play:3")

def test_discover_endpoint_persists(client, monkeypatch): ...  # monkeypatch discovery.discover → 1 speaker; assert store.speakers() has it and response found[0].name
```
(Capture the fixture with `curl -s http://192.168.1.21:1400/xml/device_description.xml`. Confirm the UDN value from the capture and use it in the assertion.)
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Live check** `tests/live/test_live_discovery.py`: `discover("192.168.1.0/24")` returns ≥4 speakers including room names `Living Room, Den, Kitchen, Patio`. Run `uv run pytest -m live tests/live/test_live_discovery.py -v` → PASS.
- [ ] **Step 6:** Commit `feat: on-demand discovery with subnet-scan fallback`.

---

### Task 5: SocoGateway snapshot (`build_state`)

**Files:**
- Create: `src/sonos_hub/soco_gateway.py`
- Test: `tests/test_build_state.py`, `tests/live/test_live_snapshot.py`

**Interfaces:**
- Produces: `RawSpeaker(uuid, ip, name, model, volume, muted, is_visible: bool, online: bool)`, `RawGroup(coordinator_uuid, member_uuids: list[str], transport: str, track_info: dict, media_info: dict, group_volume: int)`.
- Produces: `build_state(speakers: list[RawSpeaker], groups: list[RawGroup]) -> SystemState` — pure. Rules: one `Room` per **visible** speaker; invisible members (stereo-pair partners) are added to the visible partner's `member_uuids` via the group membership (an invisible uuid in a group attaches to the visible speaker with the same `name`); a group's `room_uuids` lists only visible uuids; `Track` from `track_info` (`title`, `artist`, `album`, `album_art`, `uri`) with empty strings → `None`; if `media_info` has a `channel` (radio), set `Track.station` to it.
- Produces: `SocoGateway(event_port: int)` implementing `SonosGateway`. `snapshot()` reads `soco.SoCo(ip).all_zones`/`group` once per load, then per group coordinator `get_current_transport_info()`, `get_current_track_info()`, `get_current_media_info()`, `group.volume`; per speaker `volume`, `mute`, `is_visible`, `speaker_info["model_name"]`. A speaker that raises `requests.exceptions.RequestException`/`SoCoException` becomes `online=False` with last-known values from the store.

- [ ] **Step 1: Write failing tests**
```python
def test_stereo_pair_is_one_room():
    sp = [RawSpeaker("L","1","Kitchen","Play:5",20,False,True,True),
          RawSpeaker("R","2","Kitchen","Play:5",20,False,False,True)]
    st = build_state(sp, [RawGroup("L",["L","R"],"STOPPED",{}, {}, 20)])
    assert list(st.rooms) == ["L"] and st.rooms["L"].member_uuids == ("L","R")
    assert st.groups[0].room_uuids == ("L",)

def test_empty_metadata_is_none():
    st = build_state([RawSpeaker("P","3","Patio","Connect:Amp",10,False,True,True)],
                     [RawGroup("P",["P"],"STOPPED",{"title":"","artist":""},{}, 10)])
    assert st.groups[0].track.title is None and st.groups[0].track.artist is None

def test_radio_station_name_from_media_info():
    st = build_state([RawSpeaker("P","3","Patio","Connect:Amp",10,False,True,True)],
                     [RawGroup("P",["P"],"PLAYING",{"title":"Song"},{"channel":"Example FM 101.1"},10)])
    assert st.groups[0].track.station == "Example FM 101.1"

def test_offline_speaker_kept_as_offline_room():
    st = build_state([RawSpeaker("P","3","Patio","Connect:Amp",10,False,True,False)], [RawGroup("P",["P"],"STOPPED",{},{},10)])
    assert st.rooms["P"].online is False
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement `build_state` and `SocoGateway.snapshot/load/close`. **Step 4:** Run → PASS.
- [ ] **Step 5: Live check (read-only)** `tests/live/test_live_snapshot.py`: load the 4 known IPs; snapshot has 4 rooms, every room `online`, group count == number of distinct coordinators reported by `/status/topology`-equivalent SoCo call. Run `-m live` → PASS.
- [ ] **Step 6:** Commit `feat: SocoGateway snapshot with stereo-pair folding`.

---

### Task 6: Commands — SocoGateway + REST routes

**Files:**
- Modify: `src/sonos_hub/soco_gateway.py`, `src/sonos_hub/api.py`
- Test: `tests/test_api_commands.py`, `tests/live/test_live_commands.py`

**Interfaces:**
- Produces REST (all `POST`, JSON bodies, respond `204` on success):
  `/api/groups/{coord}/play|pause|next|previous`, `/api/groups/{coord}/volume {"volume":int}`, `/api/rooms/{uuid}/volume {"volume":int}`, `/api/rooms/{uuid}/mute {"muted":bool}`, `/api/rooms/{uuid}/join {"coordinator":str}`, `/api/rooms/{uuid}/unjoin`, `/api/party`.
- Error mapping (one exception handler): `SpeakerUnreachable` → `503 {"error":"unreachable","room":<name>}`; unknown uuid → `404 {"error":"unknown_room"}`; volume outside 0–100 → `422`.
- `GET /api/state` → `SystemState.to_dict()`.
- SocoGateway command methods map 1:1 to SoCo (`play`, `pause`, `next`, `previous`, `volume=`, `group.volume=`, `mute=`, `join(SoCo)`, `unjoin`, `partymode`), wrapping network errors in `SpeakerUnreachable`. `next/previous` on a source that doesn't support it (radio) → SoCo raises `SoCoUPnPException` → `409 {"error":"not_supported"}`.

- [ ] **Step 1: Write failing tests** (against FakeGateway via `client`)
```python
def test_pause_204(client, ids): assert client.post(f"/api/groups/{ids['Living Room']}/pause").status_code == 204
def test_volume_out_of_range_422(client, ids): assert client.post(f"/api/rooms/{ids['Patio']}/volume", json={"volume":101}).status_code == 422
def test_unknown_room_404(client): assert client.post("/api/rooms/NOPE/mute", json={"muted":True}).json() == {"error":"unknown_room"}
def test_offline_503_names_room(client, ids, fake):
    fake.offline.add(ids["Patio"])
    r = client.post(f"/api/groups/{ids['Patio']}/play")
    assert r.status_code == 503 and r.json() == {"error":"unreachable","room":"Patio"}
def test_join_then_state_shows_one_group(client, ids):
    client.post(f"/api/rooms/{ids['Patio']}/join", json={"coordinator": ids["Living Room"]})
    assert len(client.get("/api/state").json()["groups"]) == 1
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Live check (silent):** set Patio's volume to its current value via SocoGateway; assert no exception and value unchanged. Run `-m live` → PASS.
- [ ] **Step 6:** Commit `feat: transport, volume, mute and grouping commands`.

---

### Task 7: StateHub, UPnP events, WebSocket push

**Files:**
- Create: `src/sonos_hub/state_hub.py`
- Modify: `src/sonos_hub/api.py`, `src/sonos_hub/soco_gateway.py`, `src/sonos_hub/main.py`
- Test: `tests/test_state_hub.py`, `tests/test_ws.py`

**Interfaces:**
- Produces: `StateHub(gateway, loop: asyncio.AbstractEventLoop, debounce_s: float = 0.2, reconcile_s: float = 60)`:
  `state -> SystemState`, `async refresh()` (snapshot in threadpool; broadcast only if `to_dict()` changed), `notify()` (thread-safe; schedules a debounced `refresh` via `loop.call_soon_threadsafe`), `subscribe() -> asyncio.Queue[dict]`, `unsubscribe(q)`, `async start()` (gateway.subscribe(self.notify), first refresh, reconcile task), `async stop()`.
- SocoGateway.subscribe: `soco.config.EVENT_LISTENER_PORT = event_port`; subscribe each coordinator/visible speaker to `avTransport`, `renderingControl`, `zoneGroupTopology` with `auto_renew=True`; the callback for every event calls `on_change()`. Re-subscribe after `load()`. Renewal failure → log + rely on reconcile.
- WebSocket `GET /ws`: on connect send `{"type":"state","state":<SystemState>}`; then send the same message on every change. Every REST command calls `await hub.refresh()` before returning, so the issuing client's state is current even if an event is lost.

- [ ] **Step 1: Write failing tests**
```python
async def test_burst_of_notifies_coalesces_to_one_refresh():
    g = CountingFake(); hub = StateHub(g, asyncio.get_running_loop(), debounce_s=0.05)
    await hub.start(); g.snapshots = 0
    for _ in range(10): hub.notify()
    await asyncio.sleep(0.15)
    assert g.snapshots == 1

async def test_unchanged_state_not_broadcast(): ...  # subscribe, refresh twice with no mutation → queue gets 0 messages

def test_ws_sends_snapshot_on_connect_and_after_command(client, ids):
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state"
        client.post(f"/api/rooms/{ids['Patio']}/mute", json={"muted": True})
        msg = ws.receive_json()
        assert msg["state"]["rooms"][ids["Patio"]]["muted"] is True
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement; wire `StateHub` into `create_app` lifespan. **Step 4:** Run → PASS.
- [ ] **Step 5: Live check (silent):** start hub against real speakers from WSL, change a room's volume from the Sonos S1 app by hand, confirm a WS message arrives within 2 s. (Manual; note result in commit message. If WSL can't receive callbacks due to Windows firewall, defer this check to Task 12 on the mini PC.)
- [ ] **Step 6:** Commit `feat: live state hub with UPnP events and websocket push`.

---

### Task 8: Favorites, radio stations, queue routes

**Files:**
- Modify: `src/sonos_hub/soco_gateway.py`, `src/sonos_hub/api.py`
- Test: `tests/test_api_sources.py`

**Interfaces:**
- REST: `GET /api/favorites` → `[Favorite]`; `POST /api/groups/{coord}/favorite {"id":str}`;
  `GET /api/stations`, `POST /api/stations {"name","url","logo_url"?}` → `201 Station`, `PUT /api/stations/{id}`, `DELETE /api/stations/{id}` → 204; `POST /api/groups/{coord}/station {"id":int}` → `gateway.play_uri(coord, url, name, radio=True)`;
  `GET /api/groups/{coord}/queue` → `[QueueItem]`; `POST .../queue/play {"index"}`, `DELETE .../queue/{index}`, `POST .../queue/move {"index","new_index"}`, `DELETE .../queue` (clear).
- SocoGateway: `favorites()` via `music_library.get_sonos_favorites()` (id = `item_id`); `play_favorite` uses the favorite's resource URI + metadata (`play_uri(uri, meta)` for radio-type, `add_to_queue` + play for container types — handle both branches); `play_uri(..., radio=True)` → `play_uri(url, title=name, force_radio=True)`. Station URL validation: must start `http://` or `https://` else 422.

- [ ] **Step 1: Write failing tests** (FakeGateway records calls in `fake.calls`)
```python
def test_play_station_uses_radio(client, ids, fake, store):
    st = client.post("/api/stations", json={"name":"Example FM","url":"http://example.com/stream"}).json()
    client.post(f"/api/groups/{ids['Patio']}/station", json={"id": st["id"]})
    assert fake.calls[-1] == ("play_uri", ids["Patio"], "http://example.com/stream", "Example FM", True)
def test_station_bad_url_422(client): assert client.post("/api/stations", json={"name":"x","url":"ftp://x"}).status_code == 422
def test_queue_move(client, ids, fake): ...  # seed 3 items; move 0→2; GET queue titles order
def test_favorites_list(client): assert len(client.get("/api/favorites").json()) == 2
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Live check (read-only):** `favorites()` returns the real Sonos Favorites list (≥0, no exception); `queue()` for each coordinator returns a list.
- [ ] **Step 6:** Commit `feat: favorites, radio stations and queue endpoints`.

---

### Task 9: SPA scaffold, API client, live store with reconnect

**Files:**
- Create: `web/package.json`, `web/vite.config.js`, `web/index.html`, `web/src/main.js`, `web/src/App.svelte`, `web/src/lib/api.js`, `web/src/lib/live.svelte.js`
- Test: `web/src/lib/live.test.js`, `web/src/lib/api.test.js`
- Modify: `src/sonos_hub/api.py` (mount `settings.static_dir` at `/`, SPA fallback to `index.html` for non-`/api`, non-`/ws` paths)

**Interfaces:**
- `npm create vite@latest web -- --template svelte`; add `@vitejs/plugin-legacy` with `targets: ['chrome >= 69']`, vitest. Dev proxy `/api` and `/ws` → `http://localhost:8080`.
- `api.js`: `export async function call(method, path, body?)` → throws `ApiError{status, error, room}` on non-2xx; named helpers per REST route from Tasks 4/6/8 (`play(coord)`, `setRoomVolume(uuid, v)`, …).
- `live.svelte.js`: `createLive({url, WebSocketImpl = WebSocket, backoff = [1000,2000,5000,10000]})` → `{ state, connected }` (Svelte 5 `$state`), reconnects forever, stepping through `backoff` and resetting it after a successful open; replaces `state` wholesale on each `{"type":"state"}` message.
- Hash routing in `App.svelte`: `#/` Rooms, `#/pick/:coord` Picker, `#/queue/:coord` Queue, `#/settings`. Bottom nav: Rooms, Settings. A banner "Reconnecting…" when `!connected`.

- [ ] **Step 1: Write failing tests** (fake WebSocket class)
```js
test('reconnects with backoff and resets after open', async () => {
  vi.useFakeTimers(); const socks = []
  class WS { constructor(){ socks.push(this) } close(){} }
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS, backoff: [1000, 2000] })
  socks[0].onclose(); vi.advanceTimersByTime(999); expect(socks.length).toBe(1)
  vi.advanceTimersByTime(1); expect(socks.length).toBe(2)
  socks[1].onclose(); vi.advanceTimersByTime(2000); expect(socks.length).toBe(3)
  socks[2].onopen(); socks[2].onclose(); vi.advanceTimersByTime(1000); expect(socks.length).toBe(4)
})
test('state replaced on message', () => { /* onmessage {type:'state', state:{rooms:{a:1},groups:[]}} → live.state.rooms.a === 1 */ })
test('ApiError carries room on 503', async () => { /* mock fetch 503 {"error":"unreachable","room":"Patio"} → rejects with e.room === 'Patio' */ })
```
- [ ] **Step 2:** `npm test` → FAIL. **Step 3:** Implement. **Step 4:** `npm test` → PASS; `npm run build` produces `web/dist` with legacy chunks.
- [ ] **Step 5:** Python test: `GET /` with a temp `static_dir` containing `index.html` returns it; `GET /rooms/anything` also returns it; `GET /api/nope` → 404 JSON. PASS.
- [ ] **Step 6:** Commit `feat: SPA scaffold with live websocket store`.

---

### Task 10: Rooms view (cards, transport, volume, grouping)

**Files:**
- Create: `web/src/routes/Rooms.svelte`, `web/src/routes/RoomCard.svelte`, `web/src/lib/format.js`
- Test: `web/src/lib/format.test.js`, `web/e2e/smoke.spec.js` (Playwright)

**Interfaces:**
- `format.js`: `nowPlaying(track) -> {line1: string, line2: string}` — station set → `{line1: station, line2: title ?? ''}`; title set → `{line1: title, line2: [artist, album].filter(Boolean).join(' — ')}`; else `{line1: 'Nothing playing', line2: ''}`.
- Rooms view: one card per **group**, ordered by coordinator room name. Card: art (placeholder if none), `nowPlaying`, play/pause toggle, prev/next, group volume slider, expandable per-room sliders + mute, "Group…" sheet listing every room with a checkbox (checked = in this group; toggling calls join/unjoin), "Music" button → `#/pick/:coord`, "Queue" → `#/queue/:coord`. Header button "All rooms" → `party()`. Offline rooms render greyed with "Offline". Errors from `ApiError` show a toast: 503 → "`<room>` isn't responding".
- Optimistic: slider moves locally while dragging; send on change (throttle 150 ms); WS state wins after release.

- [ ] **Step 1: Write failing tests**
```js
test('station first', () => expect(nowPlaying({station:'Example FM', title:'Song'})).toEqual({line1:'Example FM', line2:'Song'}))
test('nothing playing', () => expect(nowPlaying({})).toEqual({line1:'Nothing playing', line2:''}))
test('title with artist and album', () => expect(nowPlaying({title:'T', artist:'A', album:'B'})).toEqual({line1:'T', line2:'A — B'}))
```
Playwright `smoke.spec.js` (hub started with `SONOS_HUB_FAKE=1`, built SPA): page shows 2 group cards; clicking Patio's "Group…" then checking "Kitchen" results in Kitchen listed under Patio's card within 2 s; tapping "All rooms" → 1 card.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. Mobile-first layout (single column < 700 px, two columns ≥ 700 px). **Step 4:** `npm test` and `npx playwright test` → PASS.
- [ ] **Step 5:** Commit `feat: rooms view with transport, volume and grouping`.

---

### Task 11: Music picker (Favorites, Radio), Queue, Settings (Discover, stations)

**Files:**
- Create: `web/src/routes/Picker.svelte`, `web/src/routes/Queue.svelte`, `web/src/routes/Settings.svelte`
- Modify: `web/e2e/smoke.spec.js`

**Interfaces:**
- Picker `#/pick/:coord`: tabs **Favorites** | **Radio** (Spotify and PC tabs come in Plans 3/4 — render no placeholder). Tap a tile → play on that group → navigate back to `#/`.
- Queue `#/queue/:coord`: list with play-from-here, remove, move up/down buttons (no drag-and-drop in MVP), "Clear queue" with confirm.
- Settings `#/settings`: **Discover speakers** button → `POST /api/discover`, shows spinner then "Found N speakers" with the list; **Radio stations** list with add/edit/delete form (name, URL, logo URL).

- [ ] **Step 1: Write failing Playwright tests** (FAKE mode): add station "Test FM" `http://example.com/s` in Settings → it appears under Picker › Radio; tapping it returns to Rooms; Discover button shows "Found" text; Queue clear empties the list.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: music picker, queue and settings views`.

---

### Task 12: Docker image, deploy to mini PC, live acceptance

**Files:**
- Create: `Dockerfile`, `compose.yml`, `.dockerignore`, `README.md` (run/deploy/dev commands only)

**Interfaces:**
- `Dockerfile`: stage 1 `node:22-slim` → `npm ci && npm run build` in `web/`; stage 2 `python:3.12-slim` → `uv sync --frozen --no-dev`, copy `src/` and `web/dist`, `ENV SONOS_HUB_STATIC_DIR=/app/web/dist SONOS_HUB_DB_PATH=/data/hub.db`, `CMD ["uv","run","--no-dev","sonos-hub"]`. `HEALTHCHECK` curls `/api/health`.
- `compose.yml`: service `sonos-hub`, `network_mode: host`, `restart: unless-stopped`, `volumes: ["./data:/data"]`, `env_file: .env`.
- Deploy: `rsync -a --exclude node_modules --exclude .venv --exclude data ./ $HUB_SSH:~/sonos-hub/` then `ssh $HUB_SSH 'cd ~/sonos-hub && docker compose up -d --build'`.

- [ ] **Step 1:** On the mini PC confirm ports free: `ssh $HUB_SSH 'ss -ltnp | grep -E ":(8080|1401)\b" || echo free'` → `free`. If taken, pick the next free port and update `.env` there.
- [ ] **Step 2:** `docker compose build` locally → succeeds.
- [ ] **Step 3:** Deploy (commands above). `ssh $HUB_SSH 'docker compose -f ~/sonos-hub/compose.yml ps'` → `healthy`.
- [ ] **Step 4: Live acceptance from a PC browser** `http://192.168.1.10:8080`:
  - Settings › Discover → finds ≥ 4 speakers with the right room names.
  - Rooms shows the real grouping (compare with S1 app).
  - Change a volume in the **S1 app** → web UI updates within 2 s (proves UPnP events reach the container).
  - Change volume in the web UI → S1 app reflects it.
  - Reboot the mini PC (`sudo -n systemctl reboot --no-block`) → container back and healthy within 2 min, speakers listed without running Discover (SQLite cache).
- [ ] **Step 5:** Commit `chore: docker deploy to mini PC` and push when the owner asks.
