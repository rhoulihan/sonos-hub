# Rack UI — Design

Date: 2026-12-07 · Status: draft for the owner's approval

## Intent

The owner finds the web remote plain and wants it to feel like **vintage TEAC pro audio gear**. From
three mockups the owner chose **B, the black studio rack**: a matte-black rack unit with an **amber
dot-matrix display** that is the app's voice. It carries messages, short forms, and "billboard"
graphics: now-playing art, scrolling text, and idle animations. The owner also asked that the
spectrum bars "follow the track". The goal is personality without losing speed or clarity, on the
same phones, PCs and Samsung TV as today.

## Goals

1. **Every screen restyled as rack gear** on phone, PC and TV.
   - **Rooms:** each group is a "channel".
   - **Music:** a source selector.
   - **Queue:** a track index.
   - **Settings:** channel setup, alarms, Spotify and the rest.
   - **Group sheet** and **confirm dialogs.**
   - Each screen keeps everything it does today.
2. **An amber dot-matrix display** at the top of every screen, in these modes:
   - **Now playing:** the cover art dithered into dots; the rooms; title, artist and album
     scrolling; time and a progress bar.
   - **Spectrum:** bars locked to the song's tempo (Goal 3).
   - **Message:** replaces today's toasts. It flashes, scrolls once, holds, then returns to the
     previous mode.
   - **Form:** short, single-field entries (see "Forms").
   - **Idle**, when nothing plays: tape reels, a clock and a room roll call take turns.
   - **Context lines:** "SOURCE: SPOTIFY / TO ▶ KITCHEN+DEN" on Music, track counts on Queue, and
     the exact value while a knob turns.
3. **Spectrum bars follow the track** (owner chose option A, tempo-locked).
   - The hub looks up the playing song's tempo (BPM) on Deezer's public API, which needs no key.
   - Bars pulse on the beat, phase-aligned to the track position the speakers report.
   - They stop when paused, drop at a track change, and scale with the group volume.
   - A song with no known tempo falls back to a generic animation.
4. **Period controls** that still work by touch:
   - Keys with LEDs for choices and modes.
   - A slide fader plus LED ladder for volume. The ladder shows the volume **setting**, never a
     fake level.
   - Knobs for bass, treble and balance: drag up and down, or use the arrow keys.
   - Bat-handle toggles for loudness, status light and button lock.
   - A fader for line-in level.

## Non-goals

- **Real audio analysis.**
  - The speakers don't expose the audio.
  - Spotify's audio-analysis API has been closed to new apps since 2024-11-27.
  - A browser microphone needs https, and the TV has none.
  - Real bars for PC audio arrive with Plan 4, where the PC agent has the signal.
- **Option B**, analysing Deezer's 30 s preview for a per-song frequency profile. It may come
  later as an add-on.
- **Switchable themes or a light mode.** There is one look.
- **New features.** This changes the look and the display, not what the app can do. The tempo
  lookup is the one new backend piece.

## Anti-goals (a failure even if it looks great)

- **A slower remote.** Animation must never delay a tap.
- **Harder to read.** No information may live only in scrolling dot text.
- **Broken on the TV**, whose browser is about Chrome 69.
- **A fake meter presented as real.** Every bar either shows a setting or is clearly an animation.
- **Real brand marks.** No TEAC or Tascam name, logo or trade dress copied. "SH-1400" is our own
  badge.

## Decisions (owner)

- **Look:** mockup B, black studio rack (2026-12-07).
- **Display:** amber dot-matrix with all three working modes as mocked (now playing, message,
  short form). All four idle animations liked: reels, clock, spectrum, roll call.
- **Screens:** Music, Queue and Room settings mockups approved as shown (Music with source keys
  and sub-keys; Queue as a track index; Room settings as a mixer channel strip).
- **Spectrum:** option A, tempo-locked via Deezer BPM.
- **Which group the display shows:** the one you last controlled. MUSIC and QUEUE act on it, and
  its channel LED lights. After a few idle minutes, and always on the TV (no touch), the display
  rotates through the playing groups, about 20 s each. On Music, Queue and the group sheet it
  shows that screen's group.
- **Beat sync: right speed, plus a TAP key** (owner, 2026-12-07).
  - The bars run at Deezer's tempo but can't land on the beat by themselves: Deezer gives no
    beat offset, and the speakers report position in whole seconds.
  - A **TAP** key, as on studio effects units, takes four or more taps on the beat. It locks the
    beat phase for the current song, and sets the tempo too when Deezer has none.
  - My call: the tapped tempo and phase go to the hub (`POST /api/groups/{coord}/beat`), which
    pushes them to every screen, the TV included. They hold until the track changes or the
    position jumps, which means a seek.
  - A tapped tempo is also saved in the tempo cache for that song.

Mockups (local, not committed): `.superpowers/brainstorm/*/content/retro-direction.html`,
`display-jobs.html`, `other-screens.html`.

## My calls (the owner can override)

- **Display modes while playing.** Tapping the display cycles Now playing → Spectrum → Clock,
  like a hi-fi DISPLAY button. The choice is remembered per device. While idle, the reels, clock
  and roll call take turns, about 3 minutes each. The spectrum leaves the idle rotation, because
  with nothing playing it would have nothing to follow.
- **Rack ears:** thin (about 6 px) under 600 px wide; full ears with slots and screws above that.
- **PC and TV layout:** a console. The display runs across the top like a meter bridge, channel
  strips sit side by side, and the selector keys go at the side. The phone stacks the same parts
  vertically.
- **Display size:** always 32 dots tall. It is 128 dots wide on phones, and wider screens get more
  columns, so more text fits.
- **Type:**
  - The dot text uses our own 5×7 font, shipped as data, as in the mockups.
  - Panel labels use a condensed sans (Barlow Condensed, SIL OFL).
  - All fonts are bundled; nothing loads from the internet.
- **Forms.**
  - Single-field entries are typed into the display, with Cancel / Save keys under it: rename
    room, Spotify search, Spotify paste.
  - Multi-field forms are panel modules whose display shows the field being edited: add or edit
    a station, alarms, room settings.
  - The real input element keeps focus, so phone keyboards, paste, IME and screen readers all work.
    The display mirrors it.
- **Messages:** errors hold until tapped or replaced; notices clear after about 4 s. Several
  messages queue in order.
- **Key clicks:** none. The app stays silent.
- **Tempo privacy:** a Settings toggle, on by default: "Look up song tempo (sends title and artist
  to Deezer)". When it's off, the bars use the generic animation.

## How it is built

### Approaches considered

| | Chosen? | Trade-off |
|---|---|---|
| **A. Restyle in place**: a shared kit of parts (Key, Led, Fader, Knob, Toggle, LedLadder, Panel, Rack, DotDisplay) adopted by the existing 20 components; behaviour unchanged | **Yes** | Most of the existing vitest/e2e behaviour tests keep working; one look to maintain. |
| B. A second, switchable skin | No | Doubles UI upkeep; the owner wants one look. |
| C. A third-party "vintage controls" UI kit | No | Generic look, a new dependency, and risk on Chrome 69. |

- **Display rendering: a 2D canvas, dot by dot** (as in the mockups). A dot-style web font can
  only do text. It can't do dithered art, reels or bars.
- **Tempo: looked up by the hub**, not by each browser. Deezer's API has no CORS, and one lookup
  per song is cached and pushed to every screen.

### The display

- **Pure functions over a dot buffer**, tested without a browser:
  - text layout and marquee position at time *t*;
  - ordered (Bayer 4×4) dithering of a 32×32 luminance sample;
  - the reel, clock, roll-call and bar frames.
- **A thin canvas painter.** It draws a pre-rendered lit-dot sprite with `drawImage`, not one arc
  per dot.
- **Frame rate:**
  - At most 20 fps, and only while something on the display changes.
  - Paused when the page is hidden (`visibilitychange`).
  - Under `prefers-reduced-motion`, marquees become static truncation, with the full text in the
    strip or list, and animations show a still frame.
- **Accessibility.** The display is `aria-hidden`. Its content is mirrored in a visually-hidden
  `role="status"` / `aria-live="polite"` region; errors use `role="alert"`. Today's Toast
  semantics carry over.
- **Art for dithering needs same-origin pixels.**
  - Speakers serve art from `http://<speaker>:1400/getaa…`, and Spotify art comes from its CDN.
    Browsers won't let a canvas read either.
  - The hub gains an **art pass-through**, `GET /api/art?u=<url>`. It fetches only from known
    speaker IPs (port 1400) and an allowlist of Spotify image hosts.
  - The pass-through enforces a size limit (≤ 2 MB), image content types only, a short timeout,
    and a small in-memory cache.
  - The Host/Origin guard applies. It must never become an open proxy.
  - The colour art in channel strips and lists may keep loading directly.

### Tempo lookup (backend)

- **Trigger:** when a group's track changes and it has a title and artist, look up the tempo on
  Deezer:
  - `GET https://api.deezer.com/search?q=<artist title>&limit=1`, then
    `GET https://api.deezer.com/track/{id}`, which returns `bpm`.
  - Verified live on 2026-12-07: "Take Five" returns 172.3.
- **Cache:** keyed by normalised artist + title in SQLite, a schema migration. Misses are cached
  too, so a song isn't asked about again.
- **Errors:** a failure or rate limit means no BPM for now. Deezer allows about 50 requests per
  5 s.
- **Logging:** never log the title or artist.
- **What screens receive:** the group state gains `bpm: float | None`, `duration_s` and
  `position_s` + `position_at`. The latter lets screens interpolate the beat phase between pushes.
  A cheap per-group position read may be needed if the snapshot lacks it. The builder confirms
  what state already carries.
- **The toggle off** means no lookups and `bpm` None.
- **Radio:** a stream's title and artist, when its metadata carries them, are looked up the same
  way.

### Theme

- **Colours:** `app.css` variables become the rack palette:
  - panel blacks;
  - silkscreen white and greys;
  - amber `#ffb22e` for the display and lit values;
  - LED green, amber and red.
- **Shared parts:** each part is a small Svelte component with its own tests and Chrome-69-safe CSS.

## Builder-check resolutions (my calls)

- **Mockup details in scope:**
  - The four selector keys (ROOMS / MUSIC / QUEUE / SETUP). MUSIC and QUEUE act on the display's
    group (see "Open for the owner").
  - The playing track highlighted, with "TRACK n OF m" (the speakers report the track number).
  - Track durations in the queue, where the speaker's queue listing carries them.
- **Mockup details out of scope:**
  - Drag-to-reorder. The queue's EDIT key shows up/down/remove keys on each row, as today.
  - The PC source key, which Plan 4 adds.
  - The roll call's schedule and sunset lines, which Plan 2 adds. Until then the roll call shows
    the rooms and the clock.
  - The "⋯" menu, on rows that can't be queued today (radio).
- **Messages.**
  - A message wraps across the display's lines (about 21 characters × 4 on phones).
  - A longer one pages, about 3 s a page; marquee scrolling is for now-playing text only.
  - The display is pinned to the top while lists scroll.
- **Forms.** The real `<input>` is styled as the display's input line and sits inside the display
  well:
  - amber, glowing, and set in a bundled monospace pixel-style font with full Latin coverage;
  - the canvas draws only the header line and the Cancel / Save labels;
  - case, caret, selection, IME and paste all stay native.
- **Dot font coverage.**
  - Covered: uppercase ASCII, digits and punctuation.
  - Accented Latin letters fold to their base letter (é → E).
  - Anything else (CJK, emoji) shows as a hollow box.
  - The full title always also appears as real text in the strip or list.
- **The TV.**
  - An early task confirms the app loads on the real TV (an owner check). It fixes the legacy
    bundle if Chrome 69 loads the modern one (the open follow-up in `tasks/todo.md`).
  - If the TV can't hold 20 fps, the display drops to 10 fps there.
- **Art the pass-through can't serve.**
  - The display shows a dithered glyph instead (note or radio).
  - The allowlist also covers the hosts of the hub's own saved station logos.

## Constraints (unchanged from the project)

- **Chrome 69 rules** for every stylesheet, guarded by `web/test/chrome69-css.test.js`:
  - single-compound class selectors (no `:where()`);
  - no flex `gap`, `aspect-ratio`, `inset`, `clamp`/`min`/`max`, or logical properties.
  - Canvas 2D, gradients, shadows and SVG are fine.
- **Touch targets ≥ 44 px**; phones down to 320 px wide.
- **Public repo:** screenshots and fixtures use placeholders only (Living Room / Den / Kitchen /
  Patio, "Demo User", "Example Mix"). README screenshots are regenerated from FAKE mode.
- **No new heavy dependencies.** Fonts are bundled under their licences.

## Testing

- **Unit (vitest):**
  - the display's pure functions (layout, marquee, dither, frames, beat phase);
  - each kit part (knob drag and arrow keys, toggle, fader, key with LED);
  - the message queue.
- **Backend (pytest):**
  - tempo lookup: hit, miss, error and rate limit, with no network, through MockTransport;
  - the cache and its migration;
  - the toggle;
  - the art pass-through: allowlist, refusal of other hosts and IPs, size and type limits, guard.
- **Existing tests:** behaviour tests stay green. The e2e and screenshot specs are updated to the
  new markup, and a new e2e covers display mode cycling.
- **Owner checks:**
  - **The TV:** smoothness and readability across the room.
  - **The phone in daylight.**
  - **The tempo feel** on a few known songs.

## Left to the builder

- Exact dot pitch and glow, panel textures, and the exact spacing within the approved look.
- How the console layout breaks at in-between widths.
- Whether knobs also accept tap-to-step.
- Task order: the kit first, then the display, then screens one by one.

## Sequencing

This runs as its own plan right after Plan 3 merges, before Plans 2, 4 and 5. Schedules, PC
channels and the TV dashboard are then built in the new look from the start.

## Addendum (owner, 2026-12-07, after deploy)

- **Sharper cover art (Task 13).** The art is drawn at 64×64 at half pitch, with five brightness levels and auto-contrast. The 32×32 one-bit art couldn't be recognised.
- **Room controls on the Rooms page (Task 14).**
  - Each channel strip gets a **CONTROLS** key, with an LED lit while it is open. It slides open, inside that strip:
    - the BASS / TREBLE / BALANCE knobs;
    - the LOUDNESS / LIGHT / LOCK switches;
    - line-in, where the speaker has one;
    - RESET.
  - Only one strip is open at a time. Opening another slides the first closed.
  - There is no modal and no dimming. The display stays visible and shows each knob's value while it turns.
  - The slide takes about 200 ms; there is none under reduced motion.
  - My calls:
    - A grouped strip starts its panel with a row of room keys to pick which room is adjusted, beginning with the first room.
    - The Settings page loses its "Settings…" key; Rename and Pair stay there.
    - On phones the open panel pushes the strips below it down; on a PC the strip grows taller.
- **Selector keys under the display (Task 15).** ROOMS / MUSIC / QUEUE / SETUP are left-justified on the display's key row, with DISP / TAP (or CANCEL / SAVE) on the right, at every width. This supersedes the side column / bottom bar described under "My calls".
- **Icon keys option (Task 16).** A per-device ICON KEYS setting shows symbols instead of words on action and mode keys, including every key under the display.
- **Contrast boost (Task 13 fix).** A per-device CONTRAST BOOST setting (default on) applies gamma 1.8 to cover art before dithering.
