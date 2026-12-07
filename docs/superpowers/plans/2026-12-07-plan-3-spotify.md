# Sonos Hub — Plan 3: Spotify library on the speakers

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Browse the owner's Spotify library (recently played, playlists, saved albums, Liked Songs) and search the catalog in the web remote, and play any of it on any room — the speakers stream it themselves through the Spotify account already linked in the Sonos S1 app.

**Architecture:** The hub talks to two things: the Spotify Web API (browse/search only, as the owner, via a one-time Authorization Code + PKCE login) and the speakers (play by Spotify URI through SoCo's `ShareLinkPlugin`, which turns a Spotify URI into a Sonos queue item for the S1 Spotify service). Nothing streams through the hub. Tokens live in SQLite.

**Tech Stack:** existing (FastAPI, SoCo 0.32, SQLite, Svelte 5) + `httpx` as a runtime dependency (already a dev dependency) for Spotify calls.

**Spec:** `docs/superpowers/specs/2026-12-06-sonos-hub-design.md` (Sources › Spotify). This plan settles the redirect question the spec left open.

## Facts this plan rests on (checked 2026-12-07)

- Spotify **Development Mode**: app owner must hold an active Premium subscription (app stops if it lapses); ≤ 5 authorised users; **search `limit` max 10**; `GET /playlists/{id}/items` only for playlists the user owns or collaborates on (`/tracks` removed). Still available: `/me/playlists`, `/me/tracks`, `/me/albums`, `/me/player/recently-played`, `/search`, `/albums/{id}`, `/playlists/{id}`. (developer.spotify.com: blog 2026-02-06, February 2026 changelog + migration guide.)
- **Redirect URIs:** HTTPS, except loopback IP literals — `http://127.0.0.1:<port>` is allowed; `localhost` and LAN-IP http are refused.
- **Refresh tokens last 6 months** from authorisation; refreshing doesn't extend them. Access tokens 1 h.
- SoCo `ShareLinkPlugin.add_share_link_to_queue(uri, position=0, as_next=False)` supports Spotify track/album/playlist URIs; merged 2022, not confirmed on S1 by its authors → **Task 1 verifies on our speakers before anything is built.**

## Decisions

- **Login without HTTPS:** register `http://127.0.0.1:8888/callback` in the Spotify app. Settings › Spotify › Connect opens Spotify's consent page; after approving, the browser lands on an error page at `127.0.0.1` — the user copies that whole address into the hub's paste box. The hub (holding the PKCE verifier and state) exchanges the code. Works from any device, no certificates, no tunnel. Re-connect every 6 months (status shows when).
- **Never fetch other people's playlist contents** (Dev Mode forbids it, and Sonos doesn't need it): play playlists/albums by URI; Sonos expands them.
- **"Recently played lists"** = the distinct playlist/album *contexts* of `/me/player/recently-played` (limit 50), newest first, with names/art from `/playlists/{id}` / `/albums/{id}`; plus recent tracks with no context. Whether plays made through Sonos appear there is verified in Task 8.
- **Liked Songs** has no URI → the hub queues the most recent 100 liked tracks (two pages of 50).
- **Play modes:** `replace` (clear queue, add, play from the first added item — default tap), `next`, `end`.
- Client ID lives in `.env` (`SONOS_HUB_SPOTIFY_CLIENT_ID`), never committed; no client secret (PKCE).

## Global Constraints

- All Plan 1 constraints still bind (public repo placeholders, silent live tests, Chrome-69 UI rules in `ui-rules`, FAKE mode never touches the network, Host/Origin guard on every new route).
- **Tokens and codes are secrets:** never logged (including at DEBUG), never returned by any API route, never in error messages; SQLite file stays in the gitignored `data/`.
- Spotify HTTP: `httpx` with 10 s timeout; on 429 honour `Retry-After` once then fail with 503 `{"error":"spotify_busy"}`; on 401 refresh once then `{"error":"spotify_not_connected"}` (409).
- Search sends `limit=10` (never more).
- Unit tests never call Spotify: `httpx.MockTransport`. FAKE mode gets a fake Spotify library (placeholder playlists like "Example Mix") so e2e and screenshots work offline.
- Live tests stay silent: they may add items to a **stopped** group's queue and must remove exactly those items afterwards; never start playback.

## Review Focus

1. Pasted address is malformed, from another login attempt (state mismatch), or older than 10 min → clear message in the form, nothing stored.
2. Refresh token expired/revoked mid-use → library calls return `spotify_not_connected`; Settings shows "Reconnect"; Picker shows a connect prompt, not an error wall.
3. A room's coordinator changes between browsing and tapping → play goes to the tapped group's current coordinator (resolve server-side, as Plan 1 does).
4. ShareLink rejects a URI (podcast episode, region-locked) → 409 "That isn't supported for this source", queue untouched.
5. Very large library (1000+ playlists) → paged loading (50 per page, "Load more"), UI stays responsive.

---

## File Structure

```
src/sonos_hub/
  spotify_auth.py      PKCE begin/complete, token refresh, status, logout
  spotify_library.py   Web API calls → SpotifyItem lists (recent contexts, playlists, albums, liked, search)
  fake_spotify.py      offline library + auth for FAKE mode
  soco_library.py      + play_spotify (ShareLink)
  gateway.py / soco_gateway.py / fake_gateway.py   + play_spotify on the protocol
  store.py             schema v2: spotify_auth (single row), spotify_pending (state → verifier)
  api.py               /api/spotify/* routes, /api/groups/{coord}/spotify
  model.py             + SpotifyItem
web/src/
  routes/SpotifyTab.svelte, routes/SpotifyConnect.svelte (Settings card)
  lib/api.js           + spotify helpers
```

---

### Task 1: Spike — does ShareLink work on these S1 speakers? (controller + owner; no product code)

- [x] Owner: create a Spotify developer app (Premium account), add redirect URI `http://127.0.0.1:8888/callback`, enable Web API, copy the **Client ID** into the hub machine's `~/sonos-hub/.env` as `SONOS_HUB_SPOTIFY_CLIENT_ID=` and the local `.env`.
- [x] Silent check (owner approves first): list the S1 system's subscribed music services and confirm Spotify is linked; pick a **stopped** group; note its queue length; `ShareLinkPlugin(zone).add_share_link_to_queue("spotify:playlist:<a public Spotify editorial playlist id>")`; read the queue back (expect N new items with Spotify metadata); remove exactly those items; confirm the queue is back to its original contents. Repeat with an album and a track URI.
- [ ] Owner (audible, optional — skipped): play the spiked playlist from the S1 app queue for a few seconds.
- [x] **Gate:** if ShareLink fails on S1 → stop; fall back per spec (Spotify via Sonos Favorites only) and re-plan. Record the result in this plan.

**Result (2026-12-07): GO.** Developer app created (Development mode, redirect `http://127.0.0.1:8888/callback`, Web API); Client ID in both `.env` files. On a stopped S1 group, `add_share_link_to_queue` appended a public playlist (50 tracks), an album (14) and a track (1); queue items came back as `x-sonos-spotify:spotify%3atrack%3a…?sid=…` with real titles resolved by the speaker (so the S1 Spotify account link works); `add_share_link_to_queue` returns the 1-based position of the first added item. Removing everything past the original length restored the queue exactly. Notes for Task 4: SoCo 0.32 has no `MusicService.get_subscribed_services_names`; `http://<ip>:1400/status/accounts` is empty on this firmware — don't rely on either.

### Task 2: Settings, schema v2, Spotify auth (PKCE)

**Files:** `config.py`, `store.py`, `spotify_auth.py`; tests `tests/test_spotify_auth.py`, `tests/test_store.py`.

**Interfaces:**
- `Settings.spotify_client_id: str = ""` (`SONOS_HUB_SPOTIFY_CLIENT_ID`); `.env.example` documents it (empty).
- Store schema v2 (migration from v1 adds tables): `spotify_auth(id INTEGER PRIMARY KEY CHECK(id=1), refresh_token, access_token, access_expires_at REAL, authorised_at REAL, display_name)`, `spotify_pending(state TEXT PRIMARY KEY, verifier TEXT, created_at REAL)`. Methods: `save_spotify_auth(...)`, `spotify_auth() -> SpotifyAuthRow|None`, `clear_spotify_auth()`, `add_pending(state, verifier)`, `take_pending(state) -> verifier|None` (deletes; ignores rows older than 600 s).
- `SpotifyAuth(store, client_id, http: httpx.Client, clock=time.time)`:
  `begin() -> str` (auth URL: scopes `user-read-recently-played playlist-read-private playlist-read-collaborative user-library-read`, S256 challenge, random state, redirect `http://127.0.0.1:8888/callback`);
  `complete(pasted: str) -> str` (accepts the full pasted address or a bare `code`; validates state; exchanges; fetches `/me` display name; returns display name);
  `access_token() -> str` (refreshes when < 60 s left; stores rotated refresh tokens);
  `status() -> {"connected", "display_name", "expires_on"}` (expires_on = authorised_at + 182 days);
  `logout()`. Errors: `SpotifyNotConfigured`, `SpotifyNotConnected`, `SpotifyLoginError(reason)`.

- [ ] Tests (MockTransport): begin URL has the exact redirect, scopes, `code_challenge_method=S256`, and a state stored with its verifier; complete with the full pasted URL and with a bare code; state mismatch / expired pending / Spotify `error=access_denied` in the pasted URL → `SpotifyLoginError` with a readable reason and nothing stored; refresh when near expiry and rotated refresh token saved; 400 `invalid_grant` on refresh → auth cleared, `SpotifyNotConnected`; no token value ever appears in caplog output at DEBUG. Store migration v1 → v2 keeps existing rows.
- [ ] Implement; commit `feat: Spotify login with PKCE and a pasted callback address`.

### Task 3: Spotify library client

**Files:** `spotify_library.py`, `model.py`; tests `tests/test_spotify_library.py`.

**Interfaces:**
- `SpotifyItem(uri: str, kind: Literal["playlist","album","track","liked"], title: str, subtitle: str|None, art_url: str|None)` with `to_dict()`.
- `SpotifyLibrary(auth, http)`: `recent(limit=50) -> list[SpotifyItem]` (distinct contexts newest-first, then context-less tracks; names/art via `/playlists/{id}` / `/albums/{id}`, cached in-process for 1 h); `playlists(offset=0) -> Page`; `albums(offset=0) -> Page`; `liked(offset=0) -> Page`; `liked_uris(max=100) -> list[str]`; `search(q) -> {"tracks","albums","playlists"}` (limit 10 each). `Page = {"items": [...], "next_offset": int|None}` (50 per page).
- Errors: 401 → one refresh then `SpotifyNotConnected`; 429 → wait `Retry-After` (≤ 5 s) once, then `SpotifyBusy`; other ≥ 500 → `SpotifyBusy`.

- [ ] Tests with recorded-shape JSON fixtures (placeholder names, no real user data): recent de-dupes contexts and keeps order; playlist art picks the largest ≤ 640 px image; search sends `limit=10`; paging `next_offset`; 401→refresh→retry; 429 Retry-After; liked_uris caps at 100.
- [ ] Implement; commit.

### Task 4: Play Spotify on a group

**Files:** `gateway.py`, `soco_library.py`, `soco_gateway.py`, `fake_gateway.py`; tests.

**Interfaces:**
- Protocol: `play_spotify(coord: str, uris: list[str], mode: Literal["replace","next","end"]) -> None`.
- Real: resolves coordinator; `replace` → clear queue, `add_share_link_to_queue` for each URI in order, play from the first added position; `next` → `as_next=True`; `end` → append. ShareLink returning nothing / UPnP error → `NotSupported`; network → `SpeakerUnreachable`. Explicit-args rule for any raw SoCo action.
- Fake: records `("play_spotify", coord, uris, mode)`, sets the group's track to the first item's title (fake library supplies titles) and transport PLAYING.

- [ ] Tests: replace clears then adds in order and plays from 0; next/end don't clear and don't start playback if already playing; unsupported URI → NotSupported with queue untouched (stand-in at the UPnP layer like Plan 1's soco_library tests).
- [ ] Silent live test: add a public playlist to a stopped group's queue in `end` mode, assert the queue grew, remove exactly those items, assert restored. Skips unless `SONOS_HUB_SPOTIFY_LIVE=1`.
- [ ] Implement; commit.

### Task 5: REST routes + FAKE Spotify

**Files:** `api.py`, `fake_spotify.py`, `main.py`; tests `tests/test_api_spotify.py`.

**Interfaces:** `GET /api/spotify/status`; `POST /api/spotify/login` → `{"url"}`; `POST /api/spotify/complete {"pasted"}` → `{"display_name"}` or 422 `{"error":"spotify_login","reason"}`; `POST /api/spotify/logout` → 204; `GET /api/spotify/recent|playlists|albums|liked?offset=`; `GET /api/spotify/search?q=` (q 1–100 chars); `POST /api/groups/{coord}/spotify {"uri": str | "liked", "mode": "replace"|"next"|"end"}` → 204 (`liked` expands server-side via `liked_uris`). Error mapping: not configured → 409 `spotify_not_configured`; not connected → 409 `spotify_not_connected`; busy → 503 `spotify_busy`. FAKE mode wires `fake_spotify` (connected as "Demo User", placeholder library) — no network.
- [ ] Tests for every route incl. guard (foreign Origin POST refused), secrets never in any response body.
- [ ] Implement; commit.

### Task 6: Settings › Spotify card (connect / reconnect / disconnect)

**Files:** `web/src/routes/SpotifyConnect.svelte`, `Settings.svelte`, `lib/api.js`, `lib/format.js`; tests.

- [ ] UI: status line ("Connected as …, until <date>" / "Not connected" / "Not set up: add SONOS_HUB_SPOTIFY_CLIENT_ID"); **Connect** → `login()`, open the URL in a new tab, show numbered steps + a paste box ("After you approve, your browser shows an error page at 127.0.0.1 — copy the whole address from the address bar and paste it here"); errors shown on the field; **Disconnect** with in-page confirm. Text for the new error codes in `format.js`. Chrome-69 CSS rules.
- [ ] Vitest + one e2e against the FAKE hub. Commit.

### Task 7: Picker › Spotify tab

**Files:** `web/src/routes/SpotifyTab.svelte`, `Picker.svelte`; tests.

- [ ] Sub-tabs **Recent · Playlists · Albums · Liked · Search**; tiles (art/placeholder, title, subtitle); tap = play (replace) on the target group then back to Rooms (existing mounted-guard pattern); each tile has a small "⋯" button (no hover/long-press) with **Play next** / **Add to queue**; Liked tab top tile "Play Liked Songs" (uri `liked`); "Load more" paging; Search with a 300 ms debounce and min 2 chars; not-connected → prompt linking to Settings.
- [ ] Vitest + e2e (FAKE): play a playlist, play next, search, load more, not-connected prompt. Screenshot regenerated for README (`npm run screenshots`). Commit.

### Task 7b: Rename rooms (owner request, 2026-12-07)

Renames the room **on the Sonos system itself**, so the new name shows in the S1 app too.

**Files:** `gateway.py`, `soco_gateway.py`, `fake_gateway.py`, `api.py`, `store.py` (name column already exists), `web/src/routes/Settings.svelte` (+ a small `RoomNames.svelte`), `lib/api.js`; tests.

**Interfaces:**
- Protocol: `rename_room(uuid: str, name: str) -> None`. Real: set the zone name on every member of the room (a stereo pair's partner too) via `DeviceProperties.SetZoneAttributes` with explicit args (`DesiredZoneName`, `DesiredIcon` and `DesiredConfiguration` read from `GetZoneAttributes` first so icon/config are preserved); network → SpeakerUnreachable, refusal → NotSupported. Fake: renames in memory, notifies. After success the store's cached name is updated (`upsert_speaker`) and the hub refreshes.
- REST: `POST /api/rooms/{uuid}/name {"name"}` → 204. Name rules: trimmed, 1–30 characters, no control characters; 422 otherwise. Same name as another room → allowed but the response is 204 and the UI warns before sending ("Kitchen already exists — rename anyway?").
- UI: Settings › **Rooms** section listing every room (name, model, online/offline) with a **Rename** button → inline text field + Save/Cancel; offline rooms can't be renamed (button disabled with reason). Errors through the shared toast. Chrome-69 UI rules.

- [ ] Tests: API (204, 422 for empty/too long/control chars, 404 unknown, 503 offline), fake and real gateway (stand-in: SetZoneAttributes args include preserved icon/config; pair renames both members), store name updated; vitest for the rename flow incl. duplicate warning; one e2e (FAKE) rename → Rooms card shows the new name.
- [ ] Silent live test: rename a room to its current name (no visible change), assert no error; skips unless env set. **Never** change a real name in automated tests.
- [ ] Commit `feat: rename rooms`.

### Tasks 7c–7f: Speaker settings (owner request, 2026-12-07: "add them all")

Shared rules for 7c–7f: every setting is read from and written to the speakers themselves (no hub-side copy), so the S1 app stays in agreement; SoCo calls use explicit arguments; errors map as in Plan 1 (SpeakerUnreachable 503 / NotSupported 409 / SpeakerError 502 / UnknownRoom 404). A capability a model lacks (no line-in on Play:3) is **not shown**, decided by the speaker's reported capabilities, not by model-name lists. Snapshot stays lean: settings are fetched on demand when a sheet opens (`GET`), not on every refresh. FAKE mode models every setting. **Live tests never change a real setting**: read-only, or write the value just read.

#### Task 7c: Room settings sheet
- Protocol: `room_settings(uuid) -> RoomSettings` and `update_room_settings(uuid, changes: dict) -> None`. `RoomSettings`: `bass` (−10…10), `treble` (−10…10), `loudness` (bool), `balance` (−100 left … +100 right, via per-channel volume as SoCo's `balance`), `status_light` (bool), `buttons_locked` (bool), `line_in` (None, or `{name, level (1–10 or the device's range), autoplay_room_uuid|None, autoplay_volume|None (0–100), autoplay_include_linked: bool}`).
- REST: `GET /api/rooms/{uuid}/settings`; `PATCH /api/rooms/{uuid}/settings` with any subset (pydantic ranges → 422).
- UI: from Settings › Rooms, a **Room settings** sheet per room (next to Rename): sliders for bass/treble/balance (centre detent, "Reset" to flat), toggles for loudness/status light/touch-controls lock, and a Line-in section only when present. Sliders throttled like volume (150 ms, trailing send).
- Tests: ranges/422, capability gating (no line_in for Play:3 in FAKE), stand-in arg checks for each SoCo call, vitest + e2e (FAKE).

#### Task 7d: Playback modes and sleep timer on the group card
- Protocol: `set_play_mode(coord, shuffle: bool, repeat: Literal["off","all","one"])`, `set_crossfade(coord, on: bool)`, `set_sleep_timer(coord, minutes: int|None)` (None cancels; 1–180); snapshot `Group` gains `shuffle`, `repeat`, `crossfade`, `sleep_remaining_s|None` (these are cheap AVTransport reads on the coordinator — include them in the snapshot).
- REST: `POST /api/groups/{coord}/playmode {"shuffle","repeat"}`, `.../crossfade {"on"}`, `.../sleep {"minutes"|null}`.
- UI: card row with shuffle / repeat (cycles off→all→one) / crossfade toggles and a sleep button (15/30/45/60/90 min, Cancel; shows time left). Radio/stream sources: shuffle/repeat disabled (409 otherwise).

#### Task 7e: Stereo pairs
- Protocol: `create_stereo_pair(left_uuid, right_uuid)` (same model, both ungrouped & online — else 409 with a reason), `separate_stereo_pair(uuid)`.
- REST: `POST /api/pairs {"left","right"}`, `DELETE /api/pairs/{uuid}`.
- UI: Settings › Rooms › **Pair…** on an unpaired room lists compatible rooms (same model, online); pick left/right; in-page confirm ("The two speakers will become one room, named after the left speaker"); paired rooms show **Separate** with confirm. Snapshot already folds pairs (Plan 1).
- Tests: validation (model mismatch, offline, already paired, grouped), stand-in arg checks, FAKE pairing changes rooms; **no live test** (topology change).

#### Task 7f: Sonos alarms
- Protocol: `alarms() -> list[Alarm]`, `save_alarm(Alarm) -> int` (create/update), `delete_alarm(id)`. `Alarm`: `id|None, room_uuid, start "HH:MM", days (subset of MO..SU or "every day"), enabled, volume 0–100, include_linked, source: favorite id | station id | "queue"`, `duration "HH:MM"|None`. Via SoCo's `soco.alarms` (AlarmClock service) with the speaker as source of truth.
- REST: `GET /api/alarms`, `POST /api/alarms`, `PUT /api/alarms/{id}`, `DELETE /api/alarms/{id}`.
- UI: Settings › **Alarms**: list with on/off toggles; add/edit form (room, time, days, volume, source picker from Favorites/Radio, duration); delete with confirm. Note in the UI and README: Sonos alarms run on the speakers even when the hub is off (Plan 2's schedules can build on this).
- Tests: round-trip via stand-in AlarmClock XML; validation; FAKE alarms; live test read-only (`alarms()` lists without error).

### Task 7g: Recent shows Spotify-made playlists and what the hub played (owner request, 2026-12-07)

Found at T8: the owner's recently-played history listed 4 playlists, but Recent showed 1. `GET /playlists/{id}` answers **404 for playlists Spotify made** (editorial, "… Radio", mixes) to a Development Mode app, so `recent()` left them out. Spotify's public oEmbed endpoint still names them: `GET https://open.spotify.com/oembed?url=https://open.spotify.com/playlist/{id}` (no sign-in) → JSON with `title` and `thumbnail_url` (checked live 2026-12-07 on 4 such playlists). Owner also wants the hub to remember what it plays, so Recent shows it even when Spotify doesn't.

**Files:** `spotify_library.py`, `fake_spotify.py`, `store.py` (schema v4), `api.py`, `web/src/lib/api.js`, `web/src/routes/SpotifyTab.svelte`; tests.

**Interfaces:**
- `spotify_library.OEMBED_URL = "https://open.spotify.com/oembed"`. In `_context`, when a **playlist** lookup gives no item (403/404), ask oEmbed with `params={"url": f"https://open.spotify.com/playlist/{id}"}`, **no Authorization header**, through the same `self._http`. 200 with a non-empty string `title` → `SpotifyItem(key, "playlist", title, None, thumbnail_url if it is a non-empty `https://` string else None)`. Anything else (non-200, transport error, bad JSON, no title) → None, logged at WARNING by template (`oembed playlist`), never the id; never raises (Recent still shows the rest). The result (item or None) is cached like any context (LOOKUP_TTL_S). Albums unchanged.
- `RecentPlay = NamedTuple("RecentPlay", played_at: float, item: SpotifyItem)` (epoch seconds, UTC). `SpotifyReader.recent(limit) -> list[RecentPlay]`: each list once with its newest `played_at` (parsed from Spotify's ISO `played_at`, e.g. `2026-12-05T01:09:56.005Z`), and each context-less track once with its newest `played_at`, all newest first. A play whose `played_at` can't be parsed is skipped. `FakeSpotifyLibrary.recent` returns the same shape.
- `merge_recent(spotify: list[RecentPlay], hub: list[RecentPlay], limit: int = RECENT_MAX) -> list[SpotifyItem]` (pure, in `spotify_library.py`): union keyed by `item.uri`, each URI once with the newer `played_at` (and that entry's item), sorted newest first, at most `limit`.
- Store, schema v4: `CREATE TABLE spotify_history (uri TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, subtitle TEXT, art_url TEXT, played_at REAL NOT NULL);` `remember_spotify_play(item: SpotifyItem, played_at: float) -> None` (upsert; then keep only the newest `HISTORY_MAX = 50` rows), `spotify_history() -> list[RecentPlay]` (newest first), `forget_spotify_history() -> None`.
- REST: `SpotifyPlayBody` gains optional `title: str | None` (1–200 chars), `subtitle: str | None` (≤ 200), `art_url: str | None` (≤ 1000, must start `https://`; 422 otherwise). After a play request succeeds (the 204 path; for `liked` once Liked Songs' URIs were found and the first add/queueing started), the hub records it with `time.time()`: uri `liked` → `LIKED_SONGS`; a `spotify:(playlist|album|track):<id>` URI with a `title` → `SpotifyItem(uri, kind, title, subtitle, art_url)`; otherwise nothing. All three modes record. A failed play records nothing. `GET /api/spotify/recent` → `merge_recent(library.recent(), store.spotify_history())`. `POST /api/spotify/logout` also calls `forget_spotify_history()` (another account's history must not show).
- Web: `api.playSpotify(coord, item, mode)` sends `{uri, mode, title, subtitle, art_url}` from the tapped tile (the Liked tile sends uri `liked`); every caller updated.

- [ ] Tests (pytest): oEmbed fallback names a 404 playlist (title + https art), sends no Authorization header, and drops a non-https thumbnail; oEmbed 404 / 500 / transport error / bad JSON / missing title → playlist left out, others still returned, nothing raised; fallback result cached (second `recent()` makes no oEmbed call within TTL); `recent()` returns RecentPlay newest first with parsed times, unparseable `played_at` skipped; `merge_recent` dedupes by URI keeping the newer time, sorts newest first, caps at `limit`; store v3→v4 migration keeps existing rows, upsert moves a URI to the newest time, prune keeps 50, forget clears; API: play with title then GET recent lists it first (FAKE), Liked Songs recorded as Liked Songs, failed play (e.g. unknown room 404) records nothing, play without title records nothing (except liked), `art_url` `http://` → 422, logout clears history.
- [ ] Tests (vitest): tapping a tile and ⋯ Play next / Add to queue send title/subtitle/art_url. e2e (FAKE): play a playlist from Playlists → open Recent → it is the first tile.
- [ ] Silent live check (controller, after deploy): a Spotify-made playlist URI added at the end of a stopped room's queue via ShareLink is accepted, then that range removed (queue restored) — proves the speakers can play what Recent now shows.
- [ ] Commit `feat: Recent names Spotify-made playlists and remembers hub plays`.

### Task 8: Deploy + acceptance with the owner

- [ ] Deploy to the hub machine (README deploy steps); `.env` has the Client ID.
- [ ] Owner connects Spotify from a phone or PC (paste flow); status shows the name and expiry.
- [ ] Recent shows recently played lists — check whether lists played through Sonos (e.g. the earlier Christmas jazz playlist) appear; if Spotify doesn't record Sonos plays, note it in README Limitations.
- [ ] Silent checks as in Plan 1 + the Task 4 live test against a stopped group.
- [ ] Owner audible checks: tap a playlist (replace), play next, add to queue, Liked Songs, a search result.
- [ ] README: Spotify section (setup steps with placeholders, Dev Mode limits, 6-month reconnect), roadmap updated.

## Verification (whole plan)
`uv run pytest`, ruff, `npm test`, `npm run e2e`, build — all green; `-m live` silent incl. ShareLink round-trip; owner acceptance list in Task 8 ticked.
