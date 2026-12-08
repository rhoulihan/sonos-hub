import { describe, expect, test } from 'vitest'
import { dot, lit, picture } from '../../../test/dots.js'
import { createBuffer, drawText, setDot, textWidth } from './buffer.js'
import {
  clockFrame,
  contextFrame,
  formFrame,
  glyphArt,
  messageFrame,
  nowPlayingFrame,
  reelsFrame,
  rollCallFrame,
  spectrumFrame,
  valueFrame,
} from './frames.js'
import { ART_CELLS } from './layout.js'

/** `text` drawn alone into a fresh buffer the size of `buf`, as a picture of the same box. */
function textPicture(buf, text, x, y, box, opts = {}) {
  const ref = createBuffer(buf.cols, buf.rows)
  drawText(ref, text, x, y, opts)
  return picture(ref, ...box)
}

const WIDTHS = [128, 200, 256]

const np = (extra = {}) => ({
  art: null,
  glyph: 'note',
  rooms: 'Kitchen + Den',
  title: 'Example Song',
  artist: 'Example Quartet',
  album: 'Example Mix',
  positionS: 161,
  durationS: 324,
  transport: 'PLAYING',
  ...extra,
})

describe('glyphArt', () => {
  test('a 32 × 32 dithered picture for note and radio, different from each other', () => {
    const note = glyphArt('note')
    const radio = glyphArt('radio')
    for (const art of [note, radio]) {
      expect(art).toHaveLength(ART_CELLS * ART_CELLS) // the art cells, a dot each
      expect(new Set(art)).toEqual(new Set([0, 1]))
      const n = art.reduce((s, v) => s + v, 0)
      expect(n).toBeGreaterThan(60)
      expect(n).toBeLessThan(700)
    }
    expect([...note]).not.toEqual([...radio])
  })

  test('anything else is the note', () => {
    expect(glyphArt(null)).toBe(glyphArt('note'))
  })

  test('drawn once and shared, so it cannot be changed', () => {
    expect(glyphArt('radio')).toBe(glyphArt('radio'))
    expect(Object.isFrozen(glyphArt('note'))).toBe(true)
    expect(Object.isFrozen(glyphArt('radio'))).toBe(true)
  })
})

describe('nowPlayingFrame', () => {
  test('with art, columns 0–31 are left dark: the painter draws it there', () => {
    for (const glyph of ['note', 'radio']) {
      const buf = createBuffer(128, 32)
      nowPlayingFrame(buf, np({ art: new Uint8Array(64 * 64).fill(4), glyph }), 0)
      expect(lit(buf, 0, 0, 32, 32)).toBe(0)
      expect(lit(buf, 36, 0)).toBeGreaterThan(0) // the text is drawn
    }
  })

  test('without art, the glyph', () => {
    for (const glyph of ['note', 'radio']) {
      const buf = createBuffer(128, 32)
      nowPlayingFrame(buf, np({ glyph }), 0)
      const want = createBuffer(32, 32)
      glyphArt(glyph).forEach((v, i) => (want.data[i] = v))
      expect(picture(buf, 0, 0, 32, 32)).toBe(picture(want))
    }
  })

  test('nothing between the art and x = 36', () => {
    const buf = createBuffer(128, 32)
    nowPlayingFrame(buf, np({ art: new Uint8Array(4096).fill(4) }), 1.7)
    expect(lit(buf, 32, 0, 36, 30)).toBe(0)
    nowPlayingFrame(buf, np({ art: null }), 1.7)
    expect(lit(buf, 32, 0, 36, 30)).toBe(0)
  })

  test('line 1: the transport glyph at 36, then the rooms', () => {
    for (const [transport, ch] of [['PLAYING', '▶'], ['PAUSED_PLAYBACK', '‖'], ['STOPPED', '■']]) {
      const buf = createBuffer(128, 32)
      nowPlayingFrame(buf, np({ transport }), 0)
      expect(picture(buf, 36, 1, 128, 8)).toBe(
        textPicture(buf, `${ch} Kitchen + Den`, 36, 1, [36, 1, 128, 8]),
      )
    }
  })

  test('rooms may come as a list', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    nowPlayingFrame(a, np({ rooms: ['Kitchen', 'Den'] }), 0)
    nowPlayingFrame(b, np(), 0)
    expect(picture(a)).toBe(picture(b))
  })

  test('line 2: title · artist · album, the missing parts left out', () => {
    const buf = createBuffer(256, 32)
    nowPlayingFrame(buf, np({ artist: null, album: 'Example Album' }), 0)
    expect(picture(buf, 36, 11, 256, 18)).toBe(
      textPicture(buf, 'Example Song · Example Album', 36, 11, [36, 11, 256, 18]),
    )
  })

  test('line 2 scrolls when it is too long, within x ≥ 36', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    nowPlayingFrame(a, np(), 0)
    nowPlayingFrame(b, np(), 2)
    expect(picture(a, 36, 11, 128, 18)).not.toBe(picture(b, 36, 11, 128, 18))
    expect(lit(b, 32, 11, 36, 18)).toBe(0)
  })

  test('line 3: m:ss on the left and the duration on the right', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      nowPlayingFrame(buf, np(), 0)
      const box = [36, 21, cols, 28]
      const ref = createBuffer(cols, 32)
      drawText(ref, '2:41', 36, 21)
      drawText(ref, '5:24', cols - textWidth('5:24'), 21)
      expect(picture(buf, ...box)).toBe(picture(ref, ...box))
    }
  })

  test('an hour or more still reads m:ss', () => {
    const buf = createBuffer(128, 32)
    nowPlayingFrame(buf, np({ positionS: 3725.9, durationS: 4000 }), 0)
    expect(picture(buf, 36, 21, 70, 28)).toBe(textPicture(buf, '62:05', 36, 21, [36, 21, 70, 28]))
  })

  test('a progress row at y = 30: lit to the position, dim after', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      nowPlayingFrame(buf, np({ positionS: 162, durationS: 324 }), 0)
      const bright = lit(buf, 36, 30, cols, 31, 0.9)
      const all = lit(buf, 36, 30, cols, 31)
      expect(all).toBe(cols - 36)
      expect(Math.abs(bright - all / 2)).toBeLessThanOrEqual(1)
      expect(lit(buf, 32, 29, cols, 30) + lit(buf, 32, 31, cols, 32)).toBe(0)
    }
  })

  test('no duration: a dim row and no total', () => {
    const buf = createBuffer(128, 32)
    nowPlayingFrame(buf, np({ durationS: null }), 0)
    expect(lit(buf, 36, 30, 128, 31, 0.9)).toBe(0)
    expect(lit(buf, 80, 21, 128, 28)).toBe(0)
  })

  test('every field null: no throw, and no text', () => {
    const empty = {
      art: null,
      glyph: null,
      rooms: null,
      title: null,
      artist: null,
      album: null,
      positionS: null,
      durationS: null,
      transport: null,
    }
    for (const np of [empty, null]) {
      const buf = createBuffer(128, 32)
      expect(() => nowPlayingFrame(buf, np, 0)).not.toThrow()
      expect(lit(buf, 0, 0, 32, 32)).toBeGreaterThan(0)
      expect(picture(buf, 36, 1, 48, 8)).toBe(textPicture(buf, '■', 36, 1, [36, 1, 48, 8]))
      expect(lit(buf, 48, 0, 128, 9)).toBe(0)
      expect(lit(buf, 36, 9, 128, 29)).toBe(0)
      expect(lit(buf, 36, 30, 128, 31, 0.9)).toBe(0)
    }
  })

  test('only the rooms known (line-in, TV): the rooms are drawn', () => {
    const buf = createBuffer(128, 32)
    const only = { rooms: 'Living Room', title: null, artist: null, album: null }
    nowPlayingFrame(buf, { ...only, positionS: null, durationS: null, transport: null }, 0)
    expect(picture(buf, 48, 1, 128, 8)).toBe(textPicture(buf, 'Living Room', 48, 1, [48, 1, 128, 8]))
    expect(lit(buf, 36, 9, 128, 29)).toBe(0)
  })

  test('a 500-character CJK title: no throw, rooms drawn, boxes scroll inside the line', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      const title = '日本語'.repeat(167).slice(0, 500)
      for (const t of [0, 3.3, 41.7, 1e4]) {
        expect(() => nowPlayingFrame(buf, np({ title, artist: null, album: null }), t)).not.toThrow()
        expect(picture(buf, 48, 1, cols, 8)).toBe(
          textPicture(buf, 'Kitchen + Den', 48, 1, [48, 1, cols, 8]),
        )
        expect(lit(buf, 36, 11, cols, 18)).toBeGreaterThan(0)
        expect(lit(buf, 32, 11, 36, 18)).toBe(0)
      }
    }
  })

  test('long rooms scroll within line 1, after the transport glyph', () => {
    const buf = createBuffer(128, 32)
    const rooms = 'Living Room + Den + Kitchen + Patio'
    nowPlayingFrame(buf, np({ rooms }), 1)
    expect(picture(buf, 36, 1, 48, 8)).toBe(textPicture(buf, '▶', 36, 1, [36, 1, 48, 8]))
    expect(lit(buf, 48, 1, 128, 8)).toBeGreaterThan(0)
  })

  test('each frame starts from a dark buffer', () => {
    const buf = createBuffer(128, 32)
    buf.data.fill(1)
    nowPlayingFrame(buf, np(), 0)
    expect(lit(buf, 32, 0, 36, 32)).toBe(0)
  })
})

describe('spectrumFrame', () => {
  const s = (extra = {}) => ({ bpm: 120, phaseS: 0, positionS: 10, playing: true, volume: 50, ...extra })

  /** The state a frame at time t leaves, with n bars at height h and peaks at p. */
  const state = (t, { n = 16, h = 0, p = h } = {}) => ({
    t,
    bars: Array.from({ length: n }, () => ({ h, p, pv: 0 })),
  })

  /** The bars one frame (dt seconds) after dark ones. */
  const first = (buf, input, t, dt = 0.05) =>
    spectrumFrame(buf, input, t, state(t - dt, { n: Math.floor(buf.cols / 8) })).bars

  /** Runs n frames dt apart from t0 (the first one dt after prev), returning the last state. */
  function run(buf, n, input, prev = null, t0 = 0, dt = 0.05) {
    let next = prev
    for (let i = 0; i < n; i++) {
      const t = t0 + i * dt
      next = spectrumFrame(buf, { ...input(t) }, t, next)
    }
    return next
  }

  test('floor(cols / 8) bars', () => {
    for (const [cols, n] of [[128, 16], [250, 31], [256, 32]]) {
      const buf = createBuffer(cols, 32)
      const next = spectrumFrame(buf, s(), 0, null)
      expect(next.bars).toHaveLength(n)
    }
  })

  test('the state carries the time of its frame', () => {
    const buf = createBuffer(128, 32)
    expect(spectrumFrame(buf, s(), 3.5, null).t).toBe(3.5)
  })

  test('the first frame has had no time to move: dark', () => {
    const buf = createBuffer(128, 32)
    const next = spectrumFrame(buf, s({ volume: 100 }), 7, null)
    for (const bar of next.bars) expect(bar.h).toBe(0)
    expect(lit(buf)).toBe(0)
  })

  test('does not change the previous state', () => {
    const buf = createBuffer(128, 32)
    const prev = run(buf, 3, () => s())
    const copy = JSON.parse(JSON.stringify(prev))
    spectrumFrame(buf, s({ positionS: 10.2 }), 0.15, prev)
    expect(prev).toEqual(copy)
  })

  test('the same input draws the same frame', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    const prev = run(a, 5, (t) => s({ bpm: null, positionS: 10 + t }))
    expect(spectrumFrame(a, s({ bpm: null }), 3, prev)).toEqual(spectrumFrame(b, s({ bpm: null }), 3, prev))
    expect(picture(a)).toBe(picture(b))
  })

  test('bass bars peak on the beat, treble bars on the half beat', () => {
    const buf = createBuffer(128, 32)
    const onBeat = first(buf, s({ positionS: 10 }), 0)
    const halfBeat = first(buf, s({ positionS: 10.25 }), 0)
    expect(onBeat[0].h).toBeGreaterThan(2 * halfBeat[0].h)
    expect(halfBeat[15].h).toBeGreaterThan(2 * onBeat[15].h)
  })

  test('the beat follows the phase', () => {
    const buf = createBuffer(128, 32)
    const onBeat = first(buf, s({ phaseS: 0.25, positionS: 10.25 }), 0)
    const offBeat = first(buf, s({ phaseS: 0.25, positionS: 10 }), 0)
    expect(onBeat[0].h).toBeGreaterThan(2 * offBeat[0].h)
  })

  test('louder volume, taller bars', () => {
    const buf = createBuffer(128, 32)
    const loud = first(buf, s({ volume: 100 }), 0)
    const quiet = first(buf, s({ volume: 5 }), 0)
    loud.forEach((bar, i) => expect(bar.h).toBeGreaterThan(quiet[i].h))
  })

  test('bars and peaks stay within the display', () => {
    const buf = createBuffer(128, 32)
    let prev = null
    for (let i = 0; i < 200; i++) {
      prev = spectrumFrame(buf, s({ volume: 100, positionS: 10 + i / 20 }), i / 20, prev)
      for (const bar of prev.bars) {
        expect(bar.h).toBeGreaterThanOrEqual(0)
        expect(bar.p).toBeLessThan(31)
      }
    }
    expect(lit(buf)).toBeGreaterThan(0)
  })

  test('the bars move with time when there is no tempo', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    const quiet = () => s({ bpm: null, positionS: null })
    spectrumFrame(a, quiet(), 1, run(a, 20, quiet))
    spectrumFrame(b, quiet(), 4, run(b, 20, quiet, null, 2.95))
    expect(picture(a)).not.toBe(picture(b))
  })

  test('a tempo with no position still pulses, on its own clock', () => {
    const buf = createBuffer(128, 32)
    const onBeat = first(buf, s({ positionS: null }), 10)
    const halfBeat = first(buf, s({ positionS: null }), 10.25)
    expect(onBeat[0].h).toBeGreaterThan(2 * halfBeat[0].h)
  })

  test('peaks fall under gravity of 54 dots/s², whatever the frame times', () => {
    const buf = createBuffer(128, 32)
    const quiet = s({ volume: 0, positionS: 10.4 })
    let prev = state(0, { p: 20 })
    for (const t of [0.05, 0.1, 0.2, 0.35, 0.4]) {
      prev = spectrumFrame(buf, quiet, t, prev)
      expect(prev.bars[0].p).toBeCloseTo(20 - 27 * t * t)
    }
  })

  test('a peak lifted to 20 dots falls to its bar within 1.0 s, at 20 and at 10 fps', () => {
    for (const dt of [0.05, 0.1]) {
      const buf = createBuffer(128, 32)
      let prev = state(0, { p: 20 })
      let landed = null
      for (let i = 1; landed == null && i <= 40; i++) {
        prev = spectrumFrame(buf, s({ volume: 0, bpm: null }), i * dt, prev)
        if (prev.bars[0].p <= prev.bars[0].h) landed = i * dt
      }
      expect(landed).toBeGreaterThan(0.6)
      expect(landed).toBeLessThanOrEqual(1.0 + dt)
    }
  })

  test('the frame rate does not change the motion', () => {
    for (const input of [s({ positionS: 10.1, volume: 80 }), s({ bpm: null, volume: 80 })]) {
      const a = createBuffer(128, 32)
      const b = createBuffer(128, 32)
      const start = state(0, { h: 3, p: 20 })
      const at20 = run(a, 20, () => input, start, 0.05, 0.05)
      const at10 = run(b, 10, () => input, start, 0.1, 0.1)
      at20.bars.forEach((bar, i) => {
        expect(Math.abs(bar.h - at10.bars[i].h)).toBeLessThanOrEqual(1)
        expect(Math.abs(bar.p - at10.bars[i].p)).toBeLessThanOrEqual(1)
      })
    }
  })

  test('a long gap between frames counts as a quarter second', () => {
    const steady = s({ positionS: 10.1 })
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    const late = spectrumFrame(a, steady, 10, state(0)).bars
    const quarter = spectrumFrame(b, steady, 0.25, state(0)).bars
    late.forEach((bar, i) => expect(bar.h).toBeCloseTo(quarter[i].h))
    expect(late[0].h).toBeGreaterThan(0)
  })

  test('time running backwards moves nothing', () => {
    const buf = createBuffer(128, 32)
    const next = spectrumFrame(buf, s({ volume: 100 }), 4, state(5, { h: 10 }))
    for (const bar of next.bars) expect([bar.h, bar.p]).toEqual([10, 10])
  })

  test('a peak rides on top of its bar', () => {
    const buf = createBuffer(128, 32)
    const next = run(buf, 10, (t) => s({ volume: 100, positionS: 10 + t }))
    for (const bar of next.bars) expect(bar.p).toBeGreaterThanOrEqual(bar.h)
  })

  test('not playing: the bars halve every 0.05 s, their peaks with them', () => {
    const buf = createBuffer(128, 32)
    const next = spectrumFrame(buf, s({ playing: false }), 0.1, state(0, { h: 16, p: 24 }))
    for (const bar of next.bars) expect([bar.h, bar.p]).toEqual([4, 4])
  })

  test('not playing: every dot dark within 10 frames', () => {
    const buf = createBuffer(128, 32)
    const playing = run(buf, 40, (t) => s({ volume: 100, positionS: 10 + t }))
    expect(lit(buf)).toBeGreaterThan(50)
    const stopped = run(buf, 10, () => s({ playing: false, volume: 100 }), playing, 2)
    expect(lit(buf)).toBe(0)
    for (const bar of stopped.bars) expect([bar.h, bar.p]).toEqual([0, 0])
  })

  test('a fresh state that is not playing is dark', () => {
    const buf = createBuffer(128, 32)
    spectrumFrame(buf, s({ playing: false }), 0, null)
    expect(lit(buf)).toBe(0)
  })

  test('a state from a different width starts again', () => {
    const narrow = createBuffer(128, 32)
    const wide = createBuffer(256, 32)
    const prev = spectrumFrame(narrow, s(), 0, null)
    expect(spectrumFrame(wide, s(), 0.05, prev).bars).toHaveLength(32)
  })

  test('bars sit in the middle of a width that is not a multiple of 8', () => {
    const buf = createBuffer(132, 32)
    first(buf, s({ volume: 100 }), 0)
    expect(lit(buf, 0, 0, 3, 32)).toBe(0)
    expect(lit(buf, 129, 0, 132, 32)).toBe(0)
    expect(lit(buf, 3, 0, 9, 32)).toBeGreaterThan(0)
  })
})

describe('reelsFrame', () => {
  test('two reels, the counter and STBY', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      reelsFrame(buf, 0, 412)
      expect(lit(buf, 8, 0, 37, 28)).toBeGreaterThan(30)
      expect(lit(buf, cols - 37, 0, cols - 8, 28)).toBeGreaterThan(30)
      const x = Math.floor(cols / 2) - 12
      expect(picture(buf, x, 4, x + 24, 11)).toBe(textPicture(buf, '0412', x, 4, [x, 4, x + 24, 11]))
      expect(lit(buf, x, 15, x + 24, 22)).toBeGreaterThan(0)
    }
  })

  test('the reels turn', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    reelsFrame(a, 0, 1)
    reelsFrame(b, 0.5, 1)
    expect(picture(a, 0, 0, 40, 32)).not.toBe(picture(b, 0, 0, 40, 32))
  })

  test('the counter keeps four digits', () => {
    const buf = createBuffer(128, 32)
    reelsFrame(buf, 0, 123456)
    expect(picture(buf, 52, 4, 76, 11)).toBe(textPicture(buf, '3456', 52, 4, [52, 4, 76, 11]))
  })
})

describe('clockFrame', () => {
  const date = new Date(2026, 11, 7, 9, 5, 0, 100)

  test('the time large and centred, the date below', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      clockFrame(buf, date, 0)
      const x = Math.floor((cols - textWidth('09:05', 2)) / 2)
      const top = [0, 0, cols, 20]
      expect(picture(buf, ...top, 0.5)).toBe(textPicture(buf, '09:05', x, 2, top, { scale: 2 }))
      const dx = Math.floor((cols - textWidth('MON 07 DEC')) / 2)
      const low = [0, 20, cols, 32]
      expect(picture(buf, ...low, 0.5)).toBe(textPicture(buf, 'MON 07 DEC', dx, 22, low))
    }
  })

  test('the colon blinks with the second', () => {
    const buf = createBuffer(128, 32)
    clockFrame(buf, new Date(2026, 11, 7, 9, 5, 0, 600), 0)
    const x = Math.floor((128 - textWidth('09:05', 2)) / 2)
    const top = [0, 0, 128, 20]
    expect(picture(buf, ...top, 0.5)).toBe(textPicture(buf, '09 05', x, 2, top, { scale: 2 }))
  })

  test('no date: only the scan line, and no throw', () => {
    for (const bad of [null, undefined, new Date(NaN)]) {
      const buf = createBuffer(128, 32)
      expect(() => clockFrame(buf, bad, 1)).not.toThrow()
      expect(lit(buf)).toBeGreaterThan(0)
      expect(lit(buf, 0, 0, 128, 32, 0.3)).toBe(0)
    }
  })

  test('a dim scan line sweeps across', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    clockFrame(a, date, 1)
    clockFrame(b, date, 2)
    expect(picture(a)).not.toBe(picture(b))
    expect(Math.max(...a.data.filter((v) => v < 0.5))).toBeLessThanOrEqual(0.25)
  })
})

describe('rollCallFrame', () => {
  const date = new Date(2026, 11, 7, 21, 30, 0, 0)

  test('no rooms: no throw', () => {
    const buf = createBuffer(128, 32)
    expect(() => rollCallFrame(buf, [], date, 0)).not.toThrow()
    expect(() => rollCallFrame(buf, null, date, 0)).not.toThrow()
    expect(() => rollCallFrame(buf, [null, { name: null, status: null }], date, 0)).not.toThrow()
    expect(lit(buf)).toBeGreaterThan(0)
  })

  test('no date: the badge and the rooms, without the clock or the date', () => {
    for (const bad of [null, new Date(NaN)]) {
      const buf = createBuffer(128, 32)
      expect(() => rollCallFrame(buf, [{ name: 'Den', status: null }], bad, 0)).not.toThrow()
      expect(picture(buf, 0, 0, 128, 10)).toBe(textPicture(buf, 'SH-1400', 2, 1, [0, 0, 128, 10]))
      expect(picture(buf, 0, 12, 128, 21)).toBe(textPicture(buf, 'Den', 2, 14, [0, 12, 128, 21]))
      expect(lit(buf, 0, 22, 128, 32)).toBe(0)
    }
  })

  test('the badge and the clock on top', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      rollCallFrame(buf, [{ name: 'Den', status: '■ STOPPED' }], date, 0)
      const box = [0, 1, cols, 8]
      const ref = createBuffer(cols, 32)
      drawText(ref, 'SH-1400', 2, 1)
      drawText(ref, '21:30', cols - textWidth('21:30') - 2, 1)
      expect(picture(buf, ...box)).toBe(picture(ref, ...box))
    }
  })

  test('each room and its status on line 2', () => {
    const buf = createBuffer(256, 32)
    const rooms = [{ name: 'Den', status: '▶ Example Song' }, { name: 'Patio', status: null }]
    rollCallFrame(buf, rooms, date, 0)
    const box = [0, 12, 256, 21]
    expect(picture(buf, ...box)).toBe(textPicture(buf, 'Den ▶ Example Song  ·  Patio', 2, 14, box))
  })

  test('a long roll call scrolls', () => {
    const rooms = ['Living Room', 'Den', 'Kitchen', 'Patio'].map((name) => ({ name, status: '■ PAUSED' }))
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    rollCallFrame(a, rooms, date, 0)
    rollCallFrame(b, rooms, date, 1)
    expect(picture(a, 0, 12, 128, 21)).not.toBe(picture(b, 0, 12, 128, 21))
  })
})

describe('messageFrame', () => {
  const long =
    "Spotify refused the hub: check the app owner's Premium and the app's user list, " +
    'then try again in a minute or two'

  test('a short message is one page on line 1', () => {
    const buf = createBuffer(128, 32)
    expect(messageFrame(buf, { text: 'Saved', kind: 'notice' }, 0)).toEqual({ pages: 1 })
    expect(picture(buf)).toBe(textPicture(buf, 'Saved', 2, 1, [0, 0, 128, 32]))
  })

  test("an error's first line starts with '! '", () => {
    const buf = createBuffer(128, 32)
    messageFrame(buf, { text: 'Patio is offline', kind: 'error' }, 0)
    expect(picture(buf)).toBe(textPicture(buf, '! Patio is offline', 2, 1, [0, 0, 128, 32]))
  })

  test('wraps onto lines at y = 1, 9, 17 and 25', () => {
    const buf = createBuffer(128, 32)
    const text = 'one two three four five six seven eight nine ten eleven twelve'
    messageFrame(buf, { text, kind: 'notice' }, 0)
    const ref = createBuffer(128, 32)
    ;['ONE TWO THREE FOUR', 'FIVE SIX SEVEN EIGHT', 'NINE TEN ELEVEN', 'TWELVE'].forEach((l, i) =>
      drawText(ref, l, 2, [1, 9, 17, 25][i]),
    )
    expect(picture(buf)).toBe(picture(ref))
  })

  test('four lines a page, a page every 3 s, round and round', () => {
    const buf = createBuffer(128, 32)
    const { pages } = messageFrame(buf, { text: long, kind: 'notice' }, 0)
    expect(pages).toBe(2)
    const first = picture(buf)
    messageFrame(buf, { text: long, kind: 'notice' }, 2.9)
    expect(picture(buf)).toBe(first)
    messageFrame(buf, { text: long, kind: 'notice' }, 3)
    const second = picture(buf)
    expect(second).not.toBe(first)
    expect(lit(buf, 0, 9, 128, 16)).toBeGreaterThan(0)
    expect(lit(buf, 0, 17, 128, 32)).toBe(0)
    messageFrame(buf, { text: long, kind: 'notice' }, 6)
    expect(picture(buf)).toBe(first)
  })

  test('wider displays take fewer pages', () => {
    const buf = createBuffer(256, 32)
    expect(messageFrame(buf, { text: long, kind: 'notice' }, 0)).toEqual({ pages: 1 })
  })

  test('folded characters are wrapped as the glyphs they become', () => {
    const buf = createBuffer(128, 32)
    const text = 'ß'.repeat(11)
    messageFrame(buf, { text, kind: 'notice' }, 0)
    expect(lit(buf, 0, 9, 128, 16)).toBeGreaterThan(0)
    expect(lit(buf, 127, 0, 128, 32)).toBe(0)
  })

  test('no text: one blank page', () => {
    const buf = createBuffer(128, 32)
    expect(messageFrame(buf, { text: '', kind: null }, 0)).toEqual({ pages: 1 })
    expect(messageFrame(buf, null, 0)).toEqual({ pages: 1 })
    expect(lit(buf)).toBe(0)
  })
})

describe('contextFrame', () => {
  test('up to three lines at y = 1, 12 and 23', () => {
    const buf = createBuffer(128, 32)
    contextFrame(buf, ['Music', 'Favorites', 'Example Mix', 'not shown'], 0)
    const ref = createBuffer(128, 32)
    drawText(ref, 'Music', 2, 1)
    drawText(ref, 'Favorites', 2, 12)
    drawText(ref, 'Example Mix', 2, 23)
    expect(picture(buf)).toBe(picture(ref))
  })

  test('a line too long scrolls; the others stay still', () => {
    const lines = ['Queue', 'A very long playlist name that cannot fit', null]
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    contextFrame(a, lines, 0)
    contextFrame(b, lines, 2)
    expect(picture(a, 0, 0, 128, 10)).toBe(picture(b, 0, 0, 128, 10))
    expect(picture(a, 0, 10, 128, 20)).not.toBe(picture(b, 0, 10, 128, 20))
    expect(lit(a, 0, 20, 128, 32)).toBe(0)
  })

  test('no lines: blank', () => {
    const buf = createBuffer(128, 32)
    expect(() => contextFrame(buf, null, 0)).not.toThrow()
    expect(lit(buf)).toBe(0)
  })
})

describe('formFrame', () => {
  const form = (extra = {}) => ({ title: 'Paste address', save: 'Save', ...extra })
  /** The form's foot, as it is drawn without an error: the rule and the keys' labels. */
  function foot(cols, save = 'Save') {
    const ref = createBuffer(cols, 32)
    for (let x = 0; x < cols; x += 2) setDot(ref, x, 9, 0.35)
    drawText(ref, '< Cancel', 2, 25, { v: 0.5 })
    if (save) drawText(ref, `${save} >`, cols - 2 - textWidth(`${save} >`), 25, { v: 0.5 })
    return picture(ref, 0, 9, cols, 32)
  }

  test('the title on line 1, a rule at y = 9, and CANCEL and SAVE at the foot', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      formFrame(buf, form(), 0)
      expect(picture(buf, 0, 0, cols, 9)).toBe(
        textPicture(buf, 'Paste address', 2, 1, [0, 0, cols, 9]),
      )
      expect(picture(buf, 0, 9, cols, 32)).toBe(foot(cols))
    }
  })

  test("the save key's label is the form's; none when the form can't be saved", () => {
    const buf = createBuffer(128, 32)
    formFrame(buf, form({ save: 'Enter' }), 0)
    expect(picture(buf, 0, 9, 128, 32)).toBe(foot(128, 'Enter'))
    formFrame(buf, form({ save: null }), 0)
    expect(picture(buf, 0, 9, 128, 32)).toBe(foot(128, null))
  })

  test('an error takes the title line, starting "! "; the rest stays', () => {
    const buf = createBuffer(128, 32)
    formFrame(buf, form({ message: { text: 'Bad address', kind: 'error' }, age: 1 }), 0)
    expect(picture(buf, 0, 0, 128, 9)).toBe(textPicture(buf, '! Bad address', 2, 1, [0, 0, 128, 9]))
    expect(picture(buf, 0, 9, 128, 32)).toBe(foot(128))
  })

  test('a long error pages a line at a time, every 3 s by its age, round and round', () => {
    const error = "That isn't the address Spotify sent you to."
    const lines = ["! THAT ISN'T THE", 'ADDRESS SPOTIFY SENT', 'YOU TO.']
    const buf = createBuffer(128, 32)
    const at = (age) => {
      formFrame(buf, form({ message: { text: error, kind: 'error' }, age }), 0)
      return picture(buf, 0, 0, 128, 9)
    }
    expect(at(0.9)).toBe(textPicture(buf, lines[0], 2, 1, [0, 0, 128, 9]))
    expect(at(2.9)).toBe(textPicture(buf, lines[0], 2, 1, [0, 0, 128, 9]))
    expect(at(3)).toBe(textPicture(buf, lines[1], 2, 1, [0, 0, 128, 9]))
    expect(at(6)).toBe(textPicture(buf, lines[2], 2, 1, [0, 0, 128, 9]))
    expect(at(9)).toBe(textPicture(buf, lines[0], 2, 1, [0, 0, 128, 9]))
  })

  test('with flash, a new error blinks in its first 0.6 s; then it holds', () => {
    const buf = createBuffer(128, 32)
    const row = (age, flash = true, kind = 'error') => {
      formFrame(buf, form({ message: { text: 'Bad address', kind }, age, flash }), 0)
      return lit(buf, 0, 0, 128, 9)
    }
    expect(row(0.05)).toBeGreaterThan(0)
    expect(row(0.15)).toBe(0)
    expect(row(0.15, false)).toBeGreaterThan(0) // reduced motion: no blink
    expect(row(0.7)).toBeGreaterThan(0)
    expect(row(0.15, true, 'notice')).toBeGreaterThan(0) // a notice doesn't blink
  })

  test('a notice takes the title line too, without the "! "', () => {
    const buf = createBuffer(128, 32)
    formFrame(buf, form({ message: { text: 'Added to Den', kind: 'notice' }, age: 1 }), 0)
    expect(picture(buf, 0, 0, 128, 9)).toBe(textPicture(buf, 'Added to Den', 2, 1, [0, 0, 128, 9]))
  })

  test('a long title scrolls with t; without one, the title line is dark', () => {
    const title = 'Rename a room with a very long name indeed'
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    formFrame(a, form({ title }), 0)
    formFrame(b, form({ title }), 2)
    expect(picture(a, 0, 0, 128, 9)).not.toBe(picture(b, 0, 0, 128, 9))
    formFrame(a, form({ title: null }), 0)
    expect(lit(a, 0, 0, 128, 9)).toBe(0)
  })
})

describe('valueFrame', () => {
  const v = (extra = {}) => ({ label: 'Volume', value: 50, min: 0, max: 100, text: '50', ...extra })

  test('the label on line 1 and the text at scale 2 on the right', () => {
    for (const cols of WIDTHS) {
      const buf = createBuffer(cols, 32)
      valueFrame(buf, v())
      const ref = createBuffer(cols, 32)
      drawText(ref, 'Volume', 2, 1)
      drawText(ref, '50', cols - textWidth('50', 2), 4, { scale: 2 })
      expect(picture(buf, 0, 0, cols, 20)).toBe(picture(ref, 0, 0, cols, 20))
    }
  })

  test('a bar on rows 22–29, filled in proportion', () => {
    const fill = (value) => {
      const buf = createBuffer(128, 32)
      valueFrame(buf, v({ value }))
      expect(lit(buf, 0, 20, 128, 22) + lit(buf, 0, 30, 128, 32)).toBe(0)
      return lit(buf, 0, 22, 128, 30, 0.9)
    }
    expect(fill(0)).toBe(0)
    expect(fill(100)).toBeGreaterThan(0)
    expect(fill(50) * 2).toBeCloseTo(fill(100), -1)
    expect(fill(150)).toBe(fill(100))
    expect(fill(-20)).toBe(0)
  })

  test('the bar is outlined', () => {
    const buf = createBuffer(128, 32)
    valueFrame(buf, v({ value: 0 }))
    expect(lit(buf, 0, 22, 128, 30)).toBeGreaterThan(200)
  })

  test('a range across zero fills from the middle', () => {
    const buf = createBuffer(128, 32)
    valueFrame(buf, v({ label: 'Bass', value: 0, min: -10, max: 10, text: '0' }))
    expect(lit(buf, 0, 22, 128, 30, 0.9)).toBe(0)
    valueFrame(buf, v({ label: 'Bass', value: 5, min: -10, max: 10, text: '+5' }))
    expect(lit(buf, 0, 22, 64, 30, 0.9)).toBe(0)
    expect(lit(buf, 64, 22, 128, 30, 0.9)).toBeGreaterThan(0)
    valueFrame(buf, v({ label: 'Bass', value: -5, min: -10, max: 10, text: '-5' }))
    expect(lit(buf, 0, 22, 64, 30, 0.9)).toBeGreaterThan(0)
    expect(lit(buf, 65, 22, 128, 30, 0.9)).toBe(0)
  })

  test('a long label stops short of the value', () => {
    const buf = createBuffer(128, 32)
    valueFrame(buf, v({ label: 'A label far too long to fit beside it', text: '100' }))
    const x = 128 - textWidth('100', 2)
    expect(lit(buf, x - 3, 0, x, 20)).toBe(0)
  })

  test('missing parts: no throw', () => {
    const buf = createBuffer(128, 32)
    expect(() => valueFrame(buf, { label: null, value: null, min: 0, max: 0, text: null })).not.toThrow()
    expect(() => valueFrame(buf, null)).not.toThrow()
    expect(lit(buf, 0, 22, 128, 30, 0.9)).toBe(0)
  })
})
