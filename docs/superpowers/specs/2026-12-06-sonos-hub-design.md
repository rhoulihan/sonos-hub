# Sonos Hub — Design

Date: 2026-12-06 · Status: draft for the owner's approval

## Intent

The Sonos S1 app is frustrating. The owner wants one self-hosted web app on their LAN that replaces it
for daily use: a better remote, a small automation engine, and a "now playing" dashboard for the
living-room smart TV. The system is permanently S1 (Play:5 gen1 and Connect:Amp cannot run S2),
so the S1 local UPnP/SOAP API on port 1400 is a stable foundation — no Sonos cloud, no API keys.

## Goals

1. **Remote** — a responsive SPA usable from PC and phone browsers: rooms, groups, transport,
   volume, queue, and music selection.
2. **Automations** — clock-based rules: Patio on at 10:00, off at sunset; quiet hours after 22:00.
3. **TV dashboard** — a route of the same SPA, loaded in the smart TV's browser.
4. **Sources** — Spotify (primary), Sonos Favorites, internet radio, and "whatever is playing on
   my PC" (covers YouTube).

## Non-goals

- Native phone/desktop apps.
- Real-time / lip-sync PC audio. 1–3 s stream latency is accepted (owner: only matters for video).
  No line-in bridge, no USB sound card.
- Event-driven automations (presence, doorbell, TV power). Clock-based only for now.
- Home Assistant integration.
- Internet exposure, multi-user accounts, login.
- Sonos setup/admin (adding speakers, EQ, Trueplay, firmware) — the S1 app still does that.

## Anti-goals (would be a failure even if it works)

- A remote that is as slow or clunky as the S1 app — stale state, multi-tap flows, waits.
- Anything that requires the user's phone/PC to stay awake for Spotify playback to continue
  (PC channels excepted — they are, by nature, the PC's audio).

## Environment (verified 2026-12-06)

| IP | Room | Model | Firmware |
|---|---|---|---|
| 192.168.1.21 | Living Room | Play:3 | S1 57.23-83121 |
| 192.168.1.22 | Den | Play:3 | S1 57.23-83121 |
| 192.168.1.23 | Kitchen | Play:5 gen1 | S1 57.23-83121 |
| 192.168.1.24 | Patio | Connect:Amp (ZP120) | S1 57.23-83121 |

- **The fleet will grow**: more Play:3, Play:5 gen1 and gen2 units. Nothing may hard-code rooms,
  IPs or counts. New units appear after a Discover run from the web app. Expect stereo pairs (two Play:3s/Play:5s
  as one room) and must model them as one room. All units must be on S1 (the gen1 units can't
  run S2, and S1/S2 can't mix in one system) — a gen2 bought on S2 must be downgraded to S1.
- LAN 192.168.1.0/24. At time of survey: Living Room + Den + Kitchen grouped; Patio alone.
- SSDP multicast discovery failed from WSL on the owner's PC; a port-1400 scan worked. Discovery must
  not depend on multicast alone.
- Host: a small always-on Linux mini PC (Ubuntu, Docker installed), wired on the same /24 as
  the speakers at **192.168.1.10**. It also runs other workloads.
- **The host has a history of spontaneous reboots** (a burst of kernel crashes, since mitigated).
  The app must assume the host can die at any moment.

## Approaches considered

| | Chosen? | Trade-off |
|---|---|---|
| **A. Custom Python app (FastAPI + SoCo) + SPA** | **Yes** | Most code, but full control of the UX — the actual complaint. SoCo is the most mature S1 library (events, ShareLink for Spotify). |
| B. Custom Node app (`@svrooij/sonos`) | No | Same effort as A with a less proven Spotify-queueing path. |
| C. Home Assistant + cards | No | Least code, but the remote UX becomes HA's, which misses the point. |

The owner chose A, as an SPA served from the mini PC (no native apps), with the TV dashboard as a route
in the same app.

## Architecture

One Docker container on the mini PC (`network_mode: host`, required so Sonos UPnP event callbacks
reach the app and for discovery).

```
 Browsers (PC / phone / TV) ──HTTP+WebSocket──▶ FastAPI ──SoCo (SOAP :1400)──▶ Speakers
                                                  │  ▲                              │
                                                  │  └──── UPnP event callbacks ────┘
                                                  ├─ Scheduler (APScheduler + astral)
                                                  ├─ SQLite (settings, schedules, stations)
                                                  └─ Spotify Web API (search only)
```

- **State**: backend subscribes to SoCo UPnP events (AVTransport, RenderingControl,
  ZoneGroupTopology) per speaker and keeps an in-memory model of groups, track, volume, mute.
  Changes push to all browsers over one WebSocket. Clients never poll speakers. A periodic
  reconcile (e.g. 60 s) re-reads state to recover from missed events / renewal failures.
- **Discovery**: SoCo multicast discovery, falling back to a configured subnet/port-1400 scan;
  known speakers (UUID → IP) cached in SQLite and used at startup. **Scanning is on demand only**:
  a "Discover speakers" action in the web app (owner's decision — no periodic background scans).
  Topology events from known speakers still update grouping live. If a cached speaker stops
  answering, the UI flags it and suggests running Discover. Rooms are keyed by Sonos UUID, not
  IP; stereo pairs and invisible satellite members are folded into their room.
- **API**: REST for commands, WebSocket for state. Commands return fast; the event stream is the
  source of truth for UI updates.

## Features

### Remote (SPA, responsive)
- Rooms view: each group as a card — art, track, play/pause/next/prev, group volume, per-room
  volume, mute.
- Grouping: join/unjoin rooms; "all rooms" / "party" one-tap.
- Queue: view, reorder, remove, clear, play from position.
- Music picker with tabs: Spotify search, Favorites, Radio, This PC.
- Optimistic UI updates, corrected by the event stream.

### Sources
- **Spotify**: browse and search via the Spotify Web API with **user OAuth (Authorization Code
  + PKCE)**, one-time login by the owner, refresh token stored in SQLite. Gives catalog search plus
  the owner's **playlists, Liked Songs, saved albums, and recently played**. Redirect URI on the LAN
  (`http://192.168.1.10:<port>/auth/spotify/callback`; Spotify permits loopback/http only in
  limited cases — builder to confirm the allowed redirect form, fallback: complete the login
  from a browser on the mini PC via `127.0.0.1`). Requires a Spotify developer app (dev mode is
  fine for one household; needs Premium on the owner account).
  - Playback: play/enqueue on the speakers via SoCo `ShareLinkPlugin` with the Spotify URI
    (track/album/playlist), so the speakers stream directly from the account linked in S1.
    Liked Songs has no shareable URI → enqueue its tracks in batches.
  - Precondition, tested first: Spotify is linked in S1 and ShareLink works on firmware 57.23.
    **Fallback if it fails:** Spotify via Sonos Favorites only (no in-app browse playback).
- **Sonos Favorites**: listed from the speakers (`get_sonos_favorites`), one-tap play.
- **Radio**: app-managed station list (name, stream URL, logo) in SQLite, played via
  `play_uri` with `force_radio`.
- **PC channels**: each Windows PC exposes several independent audio channels, so e.g. a YouTube
  tab plays on Patio while another video plays locally or on Kitchen.
  - Channels = virtual output devices (VB-Audio Virtual Cable family). The user routes apps via
    Windows per-app output settings, or browser tabs via a per-tab output-picker extension.
  - A small **PC agent** (Python, Windows, runs at login) captures each virtual device via WASAPI
    loopback, encodes it (MP3/AAC or FLAC) and serves each as `http://<pc>:<port>/ch/<n>`.
    It registers its channels with the hub (name, URL) and heartbeats.
  - The hub lists channels in the music picker ("Office-PC · Ch 2 → Kitchen") and plays them as
    radio streams. 1–3 s latency accepted. YouTube is covered by this path.
  - The PC's real speakers/headphones stay a normal output, untouched.
  - **Video sync (added 2026-12-07).** Speakers play PC audio 1–3 s late, so video must be held
    back by the same amount. The PC agent measures the real end-to-end delay (a short chirp heard
    by the PC microphone; ms-level) and keeps the stream's delay steady (corrects clock drift).
    Two ways to apply it, chosen by an experiment that opens Plan 4:
    - **Experiment first (time-boxed, no product code):** does Chrome/Edge on Windows hold video
      back when the audio device reports a long latency (1–3 s)? Test with an existing virtual
      audio device set to a large buffer, measuring A/V offset on a sync-test video. Also cost
      out a signed Windows virtual audio driver (EV certificate + Microsoft attestation vs.
      test-signing mode, and what that does to the PC's security).
    - **If browsers honour it → latency-reporting driver:** a virtual audio device whose reported
      latency equals the measured delay, so every player (YouTube in a browser included) delays
      its own video. Sonos's internal group sync is not reverse-engineered (undocumented,
      likely closed; joining it would only tell the PC the same delay).
    - **If not → player offset:** the agent drives mpv/VLC (YouTube via yt-dlp) with an audio
      offset equal to the measured delay; browser video keeps the plain 1–3 s delay.

### Automations
- Schedule engine: APScheduler in-process; sunrise/sunset from `astral` with configured lat/long
  and timezone. Persisted in SQLite; editable in the SPA (simple form, not a rules language).
- Shipped rules (editable):
  - **Patio on** 10:00 daily — unjoin Patio, set volume (configurable), play a chosen source
    (Favorite/station/playlist).
  - **Patio off** at sunset (+ optional offset) — pause/stop Patio.
  - Conflict rules (my call, owner may override): at 10:00, if Patio is already playing something
    started manually, leave it; if Patio is grouped with others, unjoin Patio then start its source.
    At sunset, stop Patio only — if grouped, unjoin Patio and leave the other rooms playing.
  - **Quiet hours** 22:00–07:00 (end time my call) — cap volume on all rooms at a configurable
    max; enforced on entry and on any volume-change event during the window.
- Manual override: a "skip today" toggle per rule.
- Log of last runs visible in the UI.

### TV dashboard (`/tv`)
- Read-mostly, large type, high contrast, no hover-dependent UI, no input required.
- Shows every group: room names, album art, track/artist, playing state, volume; Patio schedule
  status and next sunset.
- Target: **Samsung smart TV (Tizen) built-in browser** — Chromium-based; model year unknown, so
  build with `@vitejs/plugin-legacy` targeting Chrome 69+ and verify on the real TV early.
- Must render on an older smart-TV browser: transpile to a conservative target, no reliance on
  newest CSS/JS; WebSocket with auto-reconnect; optional remote-arrow-key navigation is a
  nice-to-have.

### Reboot resilience (hub host or speakers)
- The hub is stateless-on-restart except for SQLite: settings, schedules, stations, registered PC
  channels, and a **desired-state journal** — for each group: members, source (URI + metadata),
  transport intent (playing/paused), volume — written on every user command and change event.
- On start: rediscover speakers, compare actual vs journal. Speakers keep playing Spotify/
  Favorites/radio by themselves when the hub dies, so normally nothing needs doing. Resume only
  where intent was "playing" and the speaker stopped, chiefly **PC channel streams** (which drop
  when the stream source hiccups) — re-issue the stream URI to that group.
- Scheduler catch-up: on start, evaluate what each rule says *should* be true now (Patio inside
  10:00–sunset window → on, quiet hours active → cap) and apply it; don't replay missed one-shot
  events blindly.
- The PC agent retries hub registration and keeps serving streams if the hub is down; the hub
  re-adopts registered channels when the agent heartbeats again.
- Container `restart: unless-stopped`; Docker enabled at boot. A health endpoint for the UI.

## Stack

- Backend: Python 3.12, FastAPI, uvicorn, SoCo, APScheduler, astral, httpx, SQLite.
- Frontend: Svelte + Vite (small bundle, good on TV browsers), `@vitejs/plugin-legacy` for old
  TV engines. Built into static files served by FastAPI.
- Packaging: Docker Compose, host networking, volume for SQLite + config.
- Config: env/YAML for Spotify credentials, lat/long, timezone, subnet.

## Security posture

LAN-only, no auth (household + guests on LAN can control). Bind to LAN interface; do not port-
forward. Secrets (Spotify client secret) in an env file not committed.

## Left to the builder

- Exact UI layout and visual style (mockups to be reviewed with the owner before building screens).
- Event-subscription renewal and reconnect strategy details.
- Repo layout, test approach (TDD per project norms), CI.
- Whether the PC agent is a tray app or a background service.
