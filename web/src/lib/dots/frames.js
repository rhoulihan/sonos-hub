/**
 * The display's screens. Each clears the buffer and draws a whole screen into it. They are pure:
 * the time t (seconds), the date and every piece of state come in as arguments, and nothing here
 * reads a clock or the DOM. Layout follows buf.cols (128 on phones, up to 256); the display is 32
 * dots tall.
 */
import { mss, pad2 } from '../time.js'
import { beatPulse } from './beat.js'
import {
  circle,
  clear,
  createBuffer,
  drawFitted,
  drawText,
  line,
  setDot,
  textWidth,
  wrapText,
} from './buffer.js'
import { ditherBayer } from './dither.js'
import { foldText } from './font.js'
import { ART_CELLS } from './layout.js'

/**
 * The art's side in cells (a glyph's in dots; a cover's the painter draws at double density); now
 * playing's text starts at TEXT_X. Other screens indent MARGIN.
 */
const ART = ART_CELLS
const TEXT_X = 36
const MARGIN = 2

const DAYS = Object.freeze(['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'])
const MONTHS = Object.freeze(
  ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'],
)

const clamp01 = (x) => Math.min(Math.max(x, 0), 1)

/** Whether date is a Date that holds a time. */
const isDate = (date) => typeof date?.getTime === 'function' && Number.isFinite(date.getTime())

/** The time as HH:MM, its colon lit for the first half of each second. */
const clockText = (date) =>
  `${pad2(date.getHours())}${date.getMilliseconds() < 500 ? ':' : ' '}${pad2(date.getMinutes())}`

/** The date as 'MON 07 DEC'. */
const dayText = (date) =>
  `${DAYS[date.getDay()]} ${pad2(date.getDate())} ${MONTHS[date.getMonth()]}`

// ---- Art -----------------------------------------------------------------------------------

/** A filled ellipse with radii rx, ry around (cx, cy), turned by angle radians. */
function fillEllipse(buf, cx, cy, rx, ry, angle = 0) {
  const cos = Math.cos(angle)
  const sin = Math.sin(angle)
  const r = Math.max(rx, ry)
  for (let y = Math.floor(cy - r); y <= Math.ceil(cy + r); y++) {
    for (let x = Math.floor(cx - r); x <= Math.ceil(cx + r); x++) {
      const u = (x - cx) * cos + (y - cy) * sin
      const w = (y - cy) * cos - (x - cx) * sin
      if ((u / rx) ** 2 + (w / ry) ** 2 <= 1) setDot(buf, x, y)
    }
  }
}

/** An arc of radius r around (cx, cy), from angle a0 to a1 (radians, clockwise on screen). */
function arc(buf, cx, cy, r, a0, a1) {
  for (let a = a0; a <= a1; a += 0.6 / r) setDot(buf, cx + r * Math.cos(a), cy + r * Math.sin(a))
}

/** Two beamed eighth notes. */
function drawNote(buf) {
  fillEllipse(buf, 9, 24, 4.6, 3.2, -0.35)
  fillEllipse(buf, 23, 21, 4.6, 3.2, -0.35)
  for (let y = 7; y <= 23; y++) {
    setDot(buf, 12, y)
    setDot(buf, 13, y)
  }
  for (let y = 4; y <= 20; y++) {
    setDot(buf, 26, y)
    setDot(buf, 27, y)
  }
  for (let x = 12; x <= 27; x++) {
    const top = 7 - ((x - 12) * 3) / 15
    for (let k = 0; k < 4; k++) setDot(buf, x, top + k)
  }
}

/** A radio mast sending waves. */
function drawRadio(buf) {
  fillEllipse(buf, 16, 8, 2.2, 2.2)
  line(buf, 16, 10, 10, 30)
  line(buf, 16, 10, 22, 30)
  const leg = (y) => (6 * (y - 10)) / 20
  for (const y of [17, 23, 29]) line(buf, 16 - leg(y), y, 16 + leg(y), y)
  line(buf, 16 - leg(17), 17, 16 + leg(23), 23)
  line(buf, 16 + leg(17), 17, 16 - leg(23), 23)
  for (const r of [6, 10, 14]) {
    arc(buf, 16, 8, r, -0.6, 0.6)
    arc(buf, 16, 8, r, Math.PI - 0.6, Math.PI + 0.6)
  }
}

/** A shape as a 32 × 32 bitmap, dithered over a dim glow, with a dark edge to keep it clear. */
function renderGlyph(draw) {
  const shape = createBuffer(ART, ART)
  draw(shape)
  const on = (x, y) => x >= 0 && x < ART && y >= 0 && y < ART && shape.data[y * ART + x] > 0
  const AROUND = [-1, 0, 1]
  const edge = (x, y) => AROUND.some((dy) => AROUND.some((dx) => on(x + dx, y + dy)))
  const luma = new Float32Array(ART * ART)
  for (let y = 0; y < ART; y++) {
    for (let x = 0; x < ART; x++) {
      const glow = 0.16 * Math.max(0, 1 - Math.hypot(x - 15.5, y - 15.5) / 20)
      luma[y * ART + x] = on(x, y) ? 1 : edge(x, y) ? 0 : glow
    }
  }
  return Object.freeze(Array.from(ditherBayer(luma, ART)))
}

// Drawn once: they never change.
const GLYPH_ART = Object.freeze({ note: renderGlyph(drawNote), radio: renderGlyph(drawRadio) })

/**
 * The picture shown when there is no art: 'radio' (a mast) or else a note, as 1024 dots of 0 or 1
 * like ditherBayer's 32 × 32 bitmap. Shared and frozen.
 */
export const glyphArt = (kind) => (kind === 'radio' ? GLYPH_ART.radio : GLYPH_ART.note)

/** A 32 × 32 bitmap in columns and rows 0–31. */
function drawGlyph(buf, bitmap) {
  for (let i = 0; i < ART * ART; i++) if (bitmap[i]) setDot(buf, i % ART, Math.floor(i / ART))
}

// ---- Now playing ---------------------------------------------------------------------------

const TRANSPORT = new Map([
  ['PLAYING', '▶'],
  ['TRANSITIONING', '▶'],
  ['PAUSED_PLAYBACK', '‖'],
])

/**
 * Now playing, for np = {art, glyph, rooms, title, artist, album, positionS, durationS, transport}:
 * - columns 0–31: with art (the cover's 64 × 64 levels, from art.js), left dark for the painter,
 *   which draws the art over them at double density; else the glyph ('note' or 'radio');
 * - line 1 from x = 36: ▶, ‖ or ■, then the rooms (a name or a list), scrolling if too long;
 * - line 2: the parts of title · artist · album there are, scrolling if too long;
 * - line 3: the position as m:ss on the left and the duration on the right;
 * - row 30: progress, lit up to the position and dim after.
 * Any field may be null.
 */
export function nowPlayingFrame(buf, np, t) {
  const { art, glyph, rooms, title, artist, album, positionS, durationS, transport } = np ?? {}
  const { cols } = buf
  clear(buf)
  if (!art) drawGlyph(buf, glyphArt(glyph))

  drawText(buf, TRANSPORT.get(transport) ?? '■', TEXT_X, 1)
  const roomsText = Array.isArray(rooms) ? rooms.join(' + ') : (rooms ?? '')
  drawFitted(buf, roomsText, TEXT_X + 12, cols, 1, t)

  drawFitted(buf, [title, artist, album].filter(Boolean).join(' · '), TEXT_X, cols, 11, t)

  const known = durationS > 0
  if (positionS != null) drawText(buf, mss(Math.max(0, positionS)), TEXT_X, 21, { v: 0.85 })
  if (known) drawText(buf, mss(durationS), cols - textWidth(mss(durationS)), 21, { v: 0.85 })

  const span = cols - TEXT_X
  const done = known && positionS != null ? Math.round(span * clamp01(positionS / durationS)) : 0
  for (let i = 0; i < span; i++) setDot(buf, TEXT_X + i, 30, i < done ? 1 : 0.25)
}

// ---- Spectrum ------------------------------------------------------------------------------

/** How fast a peak falls, in dots/s²: the mockup's 0.015 a frame² at 60 fps. */
const GRAVITY = 54
/** The longest a frame's step may be, so a pause (a hidden page) is not one huge jump. */
const MAX_STEP_S = 0.25
/** How fast a bar closes on its target: 1 − e^(−RATE·dt) of the gap in a step of dt. */
const RATE = 15
/** A stopped bar halves every HALF_LIFE_S seconds. */
const HALF_LIFE_S = 0.05

/** Bar i of n's share of the height: bass a little taller than treble, slightly uneven. */
function weight(i, n) {
  const u = n > 1 ? i / (n - 1) : 0
  return Math.min(1, Math.max(0.35, 1 - 0.5 * u + 0.06 * Math.sin(2.1 * i)))
}

/** Smooth movement (0–1) for bar i at time t, for a track with no tempo. */
const noise = (i, t) => Math.abs(Math.sin(t * (1.3 + i * 0.17) + i) * Math.cos(t * 0.7 + i * 0.5))

/**
 * Spectrum bars, an animation that follows the tempo (Sonos doesn't report the sound itself), for
 * s = {bpm, phaseS, positionS, playing, volume}. prev is the last call's result (or null), and
 * the return value, {t, bars: [{h, p, pv}]}, is the next one's prev: the frame's time, each bar's
 * height and peak in dots, and the peak's falling speed in dots/s. Motion follows the time between
 * frames, dt = t − prev.t (0 on the first frame, at most 0.25 s), so 20 fps and 10 fps look alike.
 * - floor(cols / 8) bars, 6 dots wide, centred.
 * - Height: volumeScale × (0.35 + 0.65 × pulse) × weight[i] of the tallest bar, closed on by
 *   1 − e^(−15·dt) of the gap. Bass bars pulse on the beat and treble bars on the half beat, the
 *   bars between blending the two. Without a bpm the pulse is smooth noise; without a position,
 *   the beat runs on t.
 * - Peaks ride on the bars and fall under gravity of 54 dots/s².
 * - Not playing: the bars halve every 0.05 s, their peaks with them; under half a dot is dark.
 */
export function spectrumFrame(buf, s, t, prev) {
  const { bpm, phaseS, positionS, playing, volume } = s ?? {}
  const { cols, rows } = buf
  clear(buf)
  const n = Math.floor(cols / 8)
  const left = Math.floor((cols - n * 8) / 2)
  const tallest = rows - 3 // room above for the peak
  const old = prev?.bars?.length === n ? prev.bars : []
  const since = t - prev?.t
  const dt = Number.isFinite(since) ? Math.min(Math.max(since, 0), MAX_STEP_S) : 0
  const close = 1 - Math.exp(-RATE * dt)
  const fade = 0.5 ** (dt / HALF_LIFE_S)
  const volumeScale = volume == null ? 1 : 0.15 + 0.85 * Math.sqrt(clamp01(volume / 100))
  const at = positionS ?? t
  const onBeat = beatPulse(bpm, phaseS, at)
  const halfBeat = bpm > 0 ? beatPulse(bpm, (phaseS ?? 0) + 30 / bpm, at) : 0

  const bars = []
  for (let i = 0; i < n; i++) {
    const { h = 0, p = 0, pv = 0 } = old[i] ?? {}
    let bar
    if (playing) {
      const u = n > 1 ? i / (n - 1) : 0
      const pulse = bpm > 0 ? (1 - u) * onBeat + u * halfBeat : noise(i, t)
      const target = tallest * volumeScale * (0.35 + 0.65 * pulse) * weight(i, n)
      const height = h + (target - h) * close
      // Falling from p at pv under gravity for dt: exact, so the frame rate doesn't matter.
      const peak = p - pv * dt - 0.5 * GRAVITY * dt * dt
      bar =
        peak > height
          ? { h: height, p: peak, pv: pv + GRAVITY * dt }
          : { h: height, p: height, pv: 0 }
    } else {
      const height = h * fade < 0.5 ? 0 : h * fade
      bar = { h: height, p: height, pv: 0 }
    }
    bars.push(bar)

    const x0 = left + i * 8 + 1
    const dots = Math.round(bar.h)
    for (let x = x0; x < x0 + 6; x++) {
      for (let y = 0; y < dots; y++) setDot(buf, x, rows - 1 - y, y > rows - 8 ? 1 : 0.85)
      if (bar.p >= 0.5) setDot(buf, x, rows - 1 - Math.round(bar.p), 1)
    }
  }
  return { t, bars }
}

// ---- Idle ----------------------------------------------------------------------------------

/** Two tape reels turning, the tape counter (4 digits; t / 3 by default) and a blinking STBY. */
export function reelsFrame(buf, t, counter = t / 3) {
  const { cols } = buf
  clear(buf)
  const mid = Math.floor(cols / 2)
  for (const [cx, speed] of [[22, 1.25], [cols - 22, 1.6]]) {
    circle(buf, cx, 14, 12, 1)
    circle(buf, cx, 14, 3, 0.9)
    for (let k = 0; k < 3; k++) {
      const a = t * speed + (k * 2 * Math.PI) / 3
      const [c, s] = [Math.cos(a), Math.sin(a)]
      line(buf, cx + 3 * c, 14 + 3 * s, cx + 11 * c, 14 + 11 * s, 0.8)
    }
  }
  line(buf, 22, 26, mid - 14, 29, 0.7)
  line(buf, mid + 14, 29, cols - 22, 26, 0.7)
  line(buf, mid - 14, 29, mid + 14, 29, 0.7)
  for (let x = mid - 6; x < mid + 6; x++) {
    setDot(buf, x, 30)
    setDot(buf, x, 31)
  }
  const count = Number.isFinite(counter) ? Math.floor(Math.abs(counter)) % 10000 : 0
  drawText(buf, String(count).padStart(4, '0'), mid - 12, 4)
  drawText(buf, 'STBY', mid - 12, 15, { v: Math.floor(t) % 2 ? 0.4 : 0.9 })
}

/**
 * A big clock (its colon blinking) with the date under it, and a dim scan line sweeping by.
 * Without a date, just the scan line.
 */
export function clockFrame(buf, date, t) {
  const { cols, rows } = buf
  clear(buf)
  if (isDate(date)) {
    const time = clockText(date)
    drawText(buf, time, Math.floor((cols - textWidth(time, 2)) / 2), 2, { scale: 2 })
    const day = dayText(date)
    drawText(buf, day, Math.floor((cols - textWidth(day)) / 2), 22, { v: 0.8 })
  }
  const sx = (Math.floor(t * 30) % (cols + 20)) - 10
  for (let y = 0; y < rows; y++) for (let k = 0; k < 4; k++) setDot(buf, sx - k, y, 0.25 - k * 0.05)
}

/**
 * The badge and the clock; under a rule, each room and its status (free text, which may start
 * with a transport glyph), scrolling when too long; and the date. Without a date, no clock or date.
 */
export function rollCallFrame(buf, rooms, date, t) {
  const { cols } = buf
  clear(buf)
  drawText(buf, 'SH-1400', MARGIN, 1, { v: 0.7 })
  if (isDate(date)) {
    const time = clockText(date)
    drawText(buf, time, cols - textWidth(time) - MARGIN, 1, { v: 0.7 })
    drawText(buf, dayText(date), MARGIN, 24, { v: 0.6 })
  }
  for (let x = 0; x < cols; x += 2) setDot(buf, x, 10, 0.35)
  const roll = (rooms ?? [])
    .filter(Boolean)
    .map(({ name, status }) => (status ? `${name ?? ''} ${status}` : (name ?? '')))
    .join('  ·  ')
  drawFitted(buf, roll || 'NO ROOMS', MARGIN, cols, 14, t, { speed: 20 })
}

// ---- Messages, context and values -----------------------------------------------------------

/**
 * A message, wrapped (as its folded glyphs) four lines a page at y = 1, 9, 17 and 25, showing
 * page floor(t / 3) % pages. An error's first line starts with '! '. Returns {pages}.
 */
export function messageFrame(buf, message, t) {
  const { text, kind } = message ?? {}
  clear(buf)
  const body = kind === 'error' ? `! ${text ?? ''}` : text
  const lines = wrapText(foldText(body), buf.cols - MARGIN)
  const pages = Math.max(1, Math.ceil(lines.length / 4))
  const page = ((Math.floor(t / 3) % pages) + pages) % pages
  lines.slice(page * 4, page * 4 + 4).forEach((l, i) => drawText(buf, l, MARGIN, 1 + 8 * i))
  return { pages }
}

/**
 * A one-field form (Display.svelte lays its real <input> over the middle): the title on line 1,
 * scrolling when too long; a rule at y = 9; '< CANCEL' at the foot, and '<save> >' on the right
 * when the form can be saved. A message ({text, kind}) shown while the form is open takes the
 * title line, wrapped, one line a page every 3 s by its `age` (seconds); an error starts '! ' and,
 * with `flash`, blinks in its first 0.6 s, as a message does.
 */
export function formFrame(buf, { title, save = null, message = null, age = 0, flash = false }, t) {
  const { cols } = buf
  clear(buf)
  if (message) {
    const error = message.kind === 'error'
    const lines = wrapText(foldText(error ? `! ${message.text}` : message.text), cols - MARGIN)
    const page = Math.floor(Math.max(0, age) / 3) % Math.max(1, lines.length)
    const blink = error && flash && age < 0.6 && Math.floor(age * 10) % 2 === 1
    if (!blink && lines.length) drawText(buf, lines[page], MARGIN, 1)
  } else {
    drawFitted(buf, title ?? '', MARGIN, cols, 1, t)
  }
  for (let x = 0; x < cols; x += 2) setDot(buf, x, 9, 0.35)
  drawText(buf, '< CANCEL', MARGIN, 25, { v: 0.5 })
  if (save) {
    const label = `${save} >`
    drawText(buf, label, cols - MARGIN - textWidth(label), 25, { v: 0.5 })
  }
}

/** Up to three lines of context at y = 1, 12 and 23; a line too long scrolls. */
export function contextFrame(buf, lines, t) {
  clear(buf)
  ;(lines ?? []).slice(0, 3).forEach((l, i) => {
    if (l) drawFitted(buf, l, MARGIN, buf.cols, [1, 12, 23][i], t)
  })
}

/**
 * A readout, such as a knob being turned: the label on line 1, text at scale 2 on the right, and
 * a bar on rows 22–29 filled to value between min and max. A range across zero fills from zero.
 */
export function valueFrame(buf, readout) {
  const { label, value, min, max, text } = readout ?? {}
  const { cols } = buf
  clear(buf)
  const big = text == null ? '' : String(text)
  const bigX = cols - textWidth(big, 2)
  if (big) drawText(buf, big, bigX, 4, { scale: 2 })
  drawText(buf, label ?? '', MARGIN, 1, { clip1: big ? bigX - 3 : cols })

  const [x0, x1] = [MARGIN, cols - 1 - MARGIN]
  for (let x = x0; x <= x1; x++) {
    setDot(buf, x, 22, 0.5)
    setDot(buf, x, 29, 0.5)
  }
  for (let y = 22; y <= 29; y++) {
    setDot(buf, x0, y, 0.5)
    setDot(buf, x1, y, 0.5)
  }
  if (value == null || !(max > min)) return
  const [a, b] = [x0 + 2, x1 - 1]
  const at = (v) => a + Math.round((b - a) * clamp01((v - min) / (max - min)))
  const from = at(min < 0 && max > 0 ? 0 : min)
  const to = at(value)
  for (let x = Math.min(from, to); x < Math.max(from, to); x++) {
    for (let y = 24; y <= 27; y++) setDot(buf, x, y)
  }
}
