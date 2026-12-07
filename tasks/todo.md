# Sonos Hub — Todo

Spec: docs/superpowers/specs/2026-12-06-sonos-hub-design.md

## Plan 1 — Hub core + remote MVP (docs/superpowers/plans/2026-12-06-plan-1-hub-core-and-remote.md)
- [x] 1 Scaffold, config, health
- [x] 2 Model, gateway protocol, FakeGateway
- [x] 3 SQLite store
- [x] 4 On-demand discovery
- [x] 5 SocoGateway snapshot
- [x] 6 Commands + REST
- [x] 7 StateHub, events, WebSocket
- [x] 8 Favorites, stations, queue
- [x] 9 SPA scaffold + live store
- [x] 10 Rooms view
- [x] 11 Picker, Queue, Settings
- [x] 12 Docker deploy + live acceptance

## Later plans
- [ ] Plan 2 — reboot resume + scheduler
- [ ] Plan 3 — Spotify
- [ ] Plan 4 — PC agent + channels (starts with the video-sync driver experiment: do browsers delay video for a high-latency audio device? + driver-signing cost)
- [ ] Plan 5 — Samsung TV dashboard

## Owner checks (audible — not automated)
- [ ] Play a Favorite (stream and playlist/album kinds)
- [ ] Play an http station and an https station
- [ ] Queue: play-from-here, move, remove, clear
- [ ] Volume changed in the web app shows in the S1 app

## Plan 1 follow-ups (from final review; deferred)
- [ ] A briefly flaky speaker can stay greyed out up to ~90 s (command readings skip down speakers; only the 60 s reconcile re-probes) — let event-triggered readings probe, or have reconcile ignore the back-off
- [ ] If the very first reading raises, clients wait on "Connecting…" until the next reconcile (60 s) — publish an empty/offline state instead
- [ ] All-offline startup: topology probe is serial (N × 3 s) — probe loaded speakers in parallel
- [ ] Parallel per-speaker snapshot reads as the fleet grows
- [ ] KeyError/ValueError from SoCo parsers on the command path → 500; widen the "unreadable" set
- [ ] "Forget speaker" in Settings (retired speakers stay as offline cards)
- [ ] Optimistic play/pause/mute can flicker for one frame if the 204 beats the WebSocket push
- [ ] LimitedWarnings never forgets a (room, kind)
- [ ] Plan 5: Chrome 69 may load the modern bundle (Svelte runtime uses globalThis) — use modernPolyfills or renderModernChunks:false; verify on the real TV
- [ ] Polish backlog from task reviews (version duplication, test-file splits, small tap targets on inline links, etc.)
