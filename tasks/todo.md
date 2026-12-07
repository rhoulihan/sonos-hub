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
- [x] Plan 3 — Spotify, rename, room settings, play modes, stereo pairs, alarms (merged 2026-12-07)
- [ ] Rack UI — docs/superpowers/plans/2026-12-07-rack-ui.md (built + reviewed 2026-12-07; owner checks pending)
- [ ] Plan 4 — PC agent + channels (starts with the video-sync driver experiment: do browsers delay video for a high-latency audio device? + driver-signing cost)
- [ ] Plan 5 — Samsung TV dashboard

## Owner checks (audible — not automated)
- [ ] Play a Favorite (stream and playlist/album kinds)
- [x] Play an http station and an https station (https fixed 2026-12-07: sent as x-rincon-mp3radio://https://…)
- [ ] Queue: play-from-here, move, remove, clear
- [ ] Volume changed in the web app shows in the S1 app

## Plan 3 owner checks still open (deferred by the owner, 2026-12-07)
- [ ] Room settings match the S1 app (bass, treble, loudness, balance, status light, button lock); line-in only on Play:5 / Connect:Amp
- [ ] Line-in autoplay: set in the S1 app, confirm the hub reads it, then flip AUTOPLAY_VERIFIED
- [ ] Play modes on a queue; disabled on radio; sleep timer shows in the S1 app
- [ ] Alarms: S1-made alarm listed; hub Mon/Wed alarm shows those days in S1; on/off, edit, delete; an alarm with an https station plays
- [ ] Stereo pair two Play:3s and separate (optional)
- [ ] TV: http://sonos on the Samsung (or a normal browser if it can't load)
- [ ] Favorite, queue edits, volume-in-S1 (Plan 1 items below)

## Plan 1 follow-ups (from final review; deferred)
- [ ] A briefly flaky speaker can stay greyed out up to ~90 s (command readings skip down speakers; only the 60 s reconcile re-probes) — let event-triggered readings probe, or have reconcile ignore the back-off
- [ ] If the very first reading raises, clients wait on "Connecting…" until the next reconcile (60 s) — publish an empty/offline state instead
- [ ] All-offline startup: topology probe is serial (N × 3 s) — probe loaded speakers in parallel
- [ ] Parallel per-speaker snapshot reads as the fleet grows
- [ ] KeyError/ValueError from SoCo parsers on the command path → 500; widen the "unreadable" set
- [ ] "Forget speaker" in Settings (retired speakers stay as offline cards)
- [ ] Optimistic play/pause/mute can flicker for one frame if the 204 beats the WebSocket push
- [ ] LimitedWarnings never forgets a (room, kind)
- [x] Plan 5: Chrome 69 may load the modern bundle (Svelte runtime uses globalThis) — use modernPolyfills or renderModernChunks:false; verify on the real TV — verified on the real TV 2026-12-07
- [ ] Polish backlog from task reviews (version duplication, test-file splits, small tap targets on inline links, etc.)

## Rack UI follow-ups (deferred by the reviews; none blocking)
- [ ] TAP with TEMPO LOOKUP off overwrites a cached, agreeing Deezer bpm (read the row regardless of the setting; keep an agreeing tap in memory only)
- [ ] Short stalls (< 3 s) keep a slightly wrong beat lock; landscape max-height rule may unpin the display while typing on old Android/Firefox
- [ ] README: browsers fetch list art directly (not through the hub) — tighten "nothing else leaves your home"
- [ ] Art pass-through: single-flight / negative cache; tempo_cache never pruned
- [ ] RoomNames `saving` gate vs busy after Cancel + reopen; SettingSlider keydown ends the detent mid-drag; SpotifyConnect stale-problem pattern
- [ ] Code health: optimistic latest-wins helper ×3, keep()/CSS duplication, literal colours → app.css vars, Display.svelte size, closed sheets mounting member controls
- [ ] Polish: knob margins at 320 px, scroll-padding-bottom for the fixed nav, "Lit rooms play together" wording, message hold by page count, status region keeps last notice text, idle mirror empty
- [ ] Docs/tests: architecture figure (sender, SQLite box, padding), FAKE placeholder cover for dithered-art screenshots, idle-clock screenshot assertion, 44 px loop over DISP/TAP/selector keys, flaky test_only_the_hub_reconcile_probes_a_down_speaker
