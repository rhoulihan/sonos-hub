import { createRawSnippet, flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { home, track } from '../../test/home.js'
import { reactive } from '../../test/reactive.svelte.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { MODE_KEY, display } from '../lib/display.svelte.js'
import { artLevels, loadArt } from '../lib/dots/art.js'
import { focus } from '../lib/focus.svelte.js'
import * as frames from '../lib/dots/frames.js'
import { createPainter } from '../lib/dots/painter.js'
import { prefs } from '../lib/prefs.svelte.js'
import { toast } from '../lib/toast.svelte.js'
import Display from './Display.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  tapBeat: vi.fn(async () => null),
}))
vi.mock('../lib/dots/art.js', async (importOriginal) => ({
  ...(await importOriginal()),
  loadArt: vi.fn(),
}))
// The real painter, its paint watched: what the display was asked to paint, art and all.
vi.mock('../lib/dots/painter.js', async (importOriginal) => {
  const real = await importOriginal()
  const createPainter = vi.fn((...args) => {
    const painter = real.createPainter(...args)
    painter.paint = vi.fn(painter.paint)
    return painter
  })
  return { ...real, createPainter }
})
// The real frames, watched: what the display was asked to draw.
vi.mock('../lib/dots/frames.js', async (importOriginal) => {
  const real = await importOriginal()
  const watched = {}
  for (const [name, fn] of Object.entries(real)) {
    watched[name] = typeof fn === 'function' && name.endsWith('Frame') ? vi.fn(fn) : fn
  }
  return watched
})

const T0 = new Date('2026-12-07T12:00:00').getTime()
const SONG = track({
  title: 'Example Song',
  artist: 'Demo Artist',
  album: 'Demo Album',
  uri: 'x-sonos-spotify:spotify%3atrack%3aexample',
  art_url: 'http://192.168.1.21:1400/getaa?s=1&u=example',
})
const playingHome = (living = {}) =>
  home({
    living: {
      transport: 'PLAYING',
      track: SONG,
      position_s: 10,
      position_at: 1000,
      duration_s: 215,
      bpm: 120,
      beat_phase_s: 0.2,
      group_volume: 30,
      ...living,
    },
  })

let target
let component
let props
let live

// requestAnimationFrame, run by hand: step() runs what is queued at the next frame's time.
let queued
let rafClock
let nextId

function step(ms = 50) {
  rafClock += ms
  const run = queued
  queued = new Map()
  for (const callback of run.values()) callback(rafClock)
  flushSync()
}

const steps = (n, ms = 50) => {
  for (let i = 0; i < n; i++) step(ms)
}

function render({ state = home(), shown = null, pinned = false, sentAt = null, selector } = {}) {
  live = fakeLive(state, { sentAt })
  props = reactive({ live, shown, pinned, selector })
  component = mount(Display, { target, props })
  flushSync()
}

const keyNamed = (name) =>
  [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === name)
const statusRegion = () => target.querySelector('[role=status][aria-live=polite]')
const mirror = () => target.querySelector('.mirror')
const alertRegion = () => target.querySelector('[role=alert]')
const root = () => target.querySelector('.display')
const lastCall = (fn) => fn.mock.calls[fn.mock.calls.length - 1]

/** Let promise callbacks run (a load settling), however deep their chain. */
async function settle() {
  for (let i = 0; i < 10; i++) await Promise.resolve()
}

beforeEach(() => {
  vi.useFakeTimers({ now: T0, toFake: ['Date', 'setTimeout', 'clearTimeout'] })
  queued = new Map()
  rafClock = 0
  nextId = 0
  vi.stubGlobal('requestAnimationFrame', (callback) => {
    queued.set(++nextId, callback)
    return nextId
  })
  vi.stubGlobal('cancelAnimationFrame', vi.fn((id) => queued.delete(id)))
  // jsdom has no 2D canvas: getContext gives null, as here (without its "not implemented" log).
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  localStorage.clear()
  display.reset()
  prefs.reset()
  toast.clear()
  vi.mocked(loadArt).mockReset().mockReturnValue(new Promise(() => {}))
  vi.mocked(api.tapBeat).mockClear()
  for (const fn of Object.values(frames)) if (vi.isMockFunction(fn)) fn.mockClear()
  target = document.createElement('div')
  document.body.append(target)
})

afterEach(() => {
  if (component) unmount(component)
  component = null
  target.remove()
  toast.clear()
  display.reset()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
  delete document.hidden
  focus.isTV = false
  document.documentElement.style.removeProperty('--display-height')
})

describe('in jsdom (no 2D context)', () => {
  test('every layer draws, nothing is painted, and nothing throws', () => {
    render({ state: playingHome(), shown: 'LR' })
    steps(3) // the group, now playing
    for (const mode of ['spectrum', 'clock']) {
      display.cycle()
      steps(3)
    }
    display.setContext(['SOURCE: SPOTIFY', 'TO ▶ KITCHEN'])
    steps(2)
    display.showValue({ label: 'DEN · BASS', value: 2, min: -10, max: 10, text: '+2' })
    steps(2)
    toast.show('Added to Patio’s queue')
    steps(2)
    display.openForm({ title: 'RENAME PATIO', value: 'Patio' })
    steps(2)
    props.shown = null
    display.reset()
    toast.clear()
    steps(2) // idle
    expect(frames.nowPlayingFrame).toHaveBeenCalled()
    expect(frames.spectrumFrame).toHaveBeenCalled()
    expect(frames.clockFrame).toHaveBeenCalled()
    expect(frames.contextFrame).toHaveBeenCalled()
    expect(frames.valueFrame).toHaveBeenCalled()
    expect(frames.messageFrame).toHaveBeenCalled()
    expect(frames.reelsFrame).toHaveBeenCalled()
  })

  test("its rack carries the one SH-1400 badge on the screen (the pages' racks have none)", () => {
    render()
    expect(target.querySelector('.badge').textContent).toBe('SH-1400')
  })

  test('the canvas is decoration, hidden from screen readers', () => {
    render()
    expect(target.querySelector('canvas').getAttribute('aria-hidden')).toBe('true')
  })
})

describe('layers', () => {
  test('nothing shown: the idle screens take turns, 3 minutes each', () => {
    render()
    expect(root().dataset.layer).toBe('idle')
    const turn = () => {
      frames.reelsFrame.mockClear()
      frames.clockFrame.mockClear()
      frames.rollCallFrame.mockClear()
      step()
      if (frames.reelsFrame.mock.calls.length) return 'reels'
      if (frames.clockFrame.mock.calls.length) return 'clock'
      if (frames.rollCallFrame.mock.calls.length) return 'rollcall'
    }
    const at = Math.floor(T0 / 180000) % 3
    const order = ['reels', 'clock', 'rollcall']
    expect(turn()).toBe(order[at])
    vi.setSystemTime(T0 + 180000)
    expect(turn()).toBe(order[(at + 1) % 3])
    vi.setSystemTime(T0 + 360000)
    expect(turn()).toBe(order[(at + 2) % 3])
  })

  test('the roll call names each room and its state', () => {
    const state = playingHome({ transport: 'PAUSED_PLAYBACK' })
    state.rooms.PAT.online = false
    render({ state })
    // The roll call's turn.
    const at = Math.floor(T0 / 180000) % 3
    vi.setSystemTime(T0 + ((2 - at + 3) % 3) * 180000)
    step()
    const [, rooms] = lastCall(frames.rollCallFrame)
    expect(rooms).toEqual([
      { name: 'Den', status: '‖' },
      { name: 'Kitchen', status: '‖' },
      { name: 'Living Room', status: '‖' },
      { name: 'Patio', status: 'OFFLINE' },
    ])
  })

  test('a message covers the group, then the group comes back', () => {
    render({ state: playingHome(), shown: 'LR' })
    expect(root().dataset.layer).toBe('group')
    toast.show('Added to the queue')
    flushSync()
    expect(root().dataset.layer).toBe('message')
    vi.advanceTimersByTime(4000)
    flushSync()
    expect(root().dataset.layer).toBe('group')
  })
})

describe('now playing', () => {
  test('the shown group: art, rooms, title, artist, album, position and transport', () => {
    render({ state: playingHome(), shown: 'LR' })
    vi.setSystemTime(T0 + 2000) // 2 s after the state came
    step()
    const [, np] = lastCall(frames.nowPlayingFrame)
    expect(np).toMatchObject({
      art: null, // still loading: the glyph
      glyph: 'note',
      rooms: ['Living Room', 'Den', 'Kitchen'],
      title: 'Example Song',
      artist: 'Demo Artist',
      album: 'Demo Album',
      positionS: 12, // 10, 2 s on (the hub sent no now: age 0)
      durationS: 215,
      transport: 'PLAYING',
    })
  })

  test('art that fails shows the glyph, and is asked for again only after 5 minutes', async () => {
    vi.mocked(loadArt).mockRejectedValue(new Error('502'))
    const radio = track({ station: 'Example FM', art_url: 'http://192.168.1.24:1400/getaa?s=1' })
    render({ state: playingHome({ track: radio }), shown: 'LR' })
    step()
    await settle()
    expect(loadArt).toHaveBeenCalledOnce()
    for (let i = 0; i < 20; i++) {
      step()
      await settle()
    }
    expect(loadArt).toHaveBeenCalledOnce()
    expect(loadArt).toHaveBeenCalledWith('http://192.168.1.24:1400/getaa?s=1')
    const [, np] = lastCall(frames.nowPlayingFrame)
    expect(np.art).toBe(null)
    expect(np.glyph).toBe('radio')
    expect(np.title).toBe('Example FM')
    vi.setSystemTime(Date.now() + 5 * 60 * 1000)
    step()
    await settle()
    expect(loadArt).toHaveBeenCalledTimes(2)
  })

  /** What the display's painter was asked to paint last: [buf, art]. */
  const painted = () => lastCall(vi.mocked(createPainter).mock.results.at(-1).value.paint)

  /** A picture's luma, as a load gives it: a ramp from dark to light. */
  const picture = () => Float32Array.from({ length: 64 * 64 }, (_, i) => (i % 64) / 63)

  test('art that loads is painted (at double density); the frame leaves its cells', async () => {
    const luma = picture()
    vi.mocked(loadArt).mockResolvedValue(luma)
    render({ state: playingHome(), shown: 'LR' })
    step()
    expect(painted()[1]).toBe(null) // still loading: the glyph, in the buffer
    await settle()
    step()
    const levels = artLevels(luma, true) // the contrast boost is on unless turned off
    expect(lastCall(frames.nowPlayingFrame)[1].art).toBe(levels)
    expect(painted()[1]).toBe(levels)
  })

  test('the contrast boost flipped: the art is dithered again and painted at once', async () => {
    const luma = picture()
    vi.mocked(loadArt).mockResolvedValue(luma)
    render({ state: playingHome(), shown: 'LR' })
    step()
    await settle()
    step()
    expect(painted()[1]).toBe(artLevels(luma, true))
    prefs.setContrastBoost(false)
    step()
    expect(painted()[1]).toBe(artLevels(luma, false))
    expect([...painted()[1]]).not.toEqual([...artLevels(luma, true)])
    prefs.setContrastBoost(true)
    step()
    expect(painted()[1]).toBe(artLevels(luma, true))
    expect(loadArt).toHaveBeenCalledOnce() // not loaded again
  })

  test('the art is painted only while now playing shows', async () => {
    const luma = picture()
    vi.mocked(loadArt).mockResolvedValue(luma)
    const levels = artLevels(luma, true)
    render({ state: playingHome(), shown: 'LR' })
    step()
    await settle()
    step()
    expect(painted()[1]).toBe(levels)
    toast.show('Added to Patio’s queue') // a message over the group
    step()
    expect(painted()[1]).toBe(null)
    toast.clear()
    step()
    expect(painted()[1]).toBe(levels)
    display.cycle() // spectrum
    step()
    expect(painted()[1]).toBe(null)
    display.cycle() // clock
    step()
    expect(painted()[1]).toBe(null)
    props.shown = null // idle
    step()
    expect(painted()[1]).toBe(null)
  })
})

describe('spectrum', () => {
  test("follows the group's tempo, phase, position, transport and volume", () => {
    display.cycle()
    render({ state: playingHome(), shown: 'LR' })
    step()
    const [, s] = lastCall(frames.spectrumFrame)
    expect(s).toEqual({ bpm: 120, phaseS: 0.2, positionS: 10, playing: true, volume: 30 })
  })

  test('carries its state frame to frame, and a new track URI drops the bars', () => {
    display.cycle()
    render({ state: playingHome(), shown: 'LR' })
    steps(3)
    const prev = lastCall(frames.spectrumFrame)[3]
    expect(prev).not.toBe(null)
    live.set(playingHome({ track: { ...SONG, uri: 'x-sonos-spotify:other' } }))
    step()
    expect(lastCall(frames.spectrumFrame)[3]).toBe(null)
    step()
    expect(lastCall(frames.spectrumFrame)[3]).not.toBe(null)
  })
})

describe('spectrum, more', () => {
  test('another group on the same track URI drops the bars too', () => {
    display.cycle()
    const state = playingHome()
    state.groups[0] = { ...state.groups[1], coordinator_uuid: 'PAT', room_uuids: ['PAT'] }
    render({ state, shown: 'LR' })
    steps(3)
    props.shown = 'PAT'
    flushSync()
    step()
    expect(lastCall(frames.spectrumFrame)[3]).toBe(null)
  })

  test('reduced motion: the still bars are worked out once, not every frame', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true, addListener() {}, removeListener() {} }))
    display.cycle()
    render({ state: playingHome(), shown: 'LR' })
    step()
    const once = frames.spectrumFrame.mock.calls.length
    expect(once).toBeGreaterThan(0)
    steps(10)
    expect(frames.spectrumFrame.mock.calls.length).toBe(once)
    live.set(playingHome({ bpm: 90 })) // another tempo: worked out again
    flushSync()
    step()
    expect(frames.spectrumFrame.mock.calls.length).toBeGreaterThan(once)
  })
})

describe('frame rate', () => {
  test('at most 20 frames a second on a 60 Hz screen', () => {
    render()
    frames.reelsFrame.mockClear()
    vi.setSystemTime(T0 - (T0 % 540000)) // the reels' turn
    steps(60, 1000 / 60)
    expect(frames.reelsFrame.mock.calls.length).toBeGreaterThanOrEqual(19)
    expect(frames.reelsFrame.mock.calls.length).toBeLessThanOrEqual(20)
  })

  test('and on a 144 Hz one', () => {
    render()
    vi.setSystemTime(T0 - (T0 % 540000))
    frames.reelsFrame.mockClear()
    steps(144, 1000 / 144)
    expect(frames.reelsFrame.mock.calls.length).toBeLessThanOrEqual(20)
    expect(frames.reelsFrame.mock.calls.length).toBeGreaterThanOrEqual(19)
  })

  test('10 frames a second on the TV', () => {
    focus.isTV = true
    render()
    vi.setSystemTime(T0 - (T0 % 540000))
    frames.reelsFrame.mockClear()
    steps(60, 1000 / 60)
    expect(frames.reelsFrame.mock.calls.length).toBeLessThanOrEqual(10)
    expect(frames.reelsFrame.mock.calls.length).toBeGreaterThanOrEqual(9)
  })

  test('stops while the page is hidden, and resumes when it is back (Review Focus 4)', () => {
    render()
    expect(queued.size).toBe(1)
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true })
    document.dispatchEvent(new Event('visibilitychange'))
    expect(cancelAnimationFrame).toHaveBeenCalled()
    expect(queued.size).toBe(0)
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => false })
    document.dispatchEvent(new Event('visibilitychange'))
    expect(queued.size).toBe(1)
  })

  test('unmounting stops it', () => {
    render()
    unmount(component)
    component = null
    expect(queued.size).toBe(0)
  })

  test('a change to reduced motion while open is followed', () => {
    let changed
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addListener: (listener) => (changed = listener),
      removeListener() {},
    }))
    render({ state: playingHome(), shown: 'LR' })
    steps(3)
    expect(lastCall(frames.nowPlayingFrame)[2]).toBeGreaterThan(0)
    changed({ matches: true })
    steps(2)
    expect(lastCall(frames.nowPlayingFrame)[2]).toBe(0)
    changed({ matches: false })
    steps(2)
    expect(lastCall(frames.nowPlayingFrame)[2]).toBeGreaterThan(0)
  })

  test('reduced motion: still frames (time stands at 0)', () => {
    vi.stubGlobal('matchMedia', (query) => ({
      matches: query.includes('reduce'),
      addListener() {},
      removeListener() {},
    }))
    render({ state: playingHome(), shown: 'LR' })
    steps(3)
    expect(lastCall(frames.nowPlayingFrame)[2]).toBe(0)
  })
})

describe('sizing', () => {
  test('sized at once, then a burst of resizes settles for 100 ms; scroll padding follows', () => {
    let width = 360
    let height = 150
    let resized
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback) {
          resized = callback
        }
        observe() {}
        disconnect() {}
      },
    )
    vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(() => width)
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(() => height)
    render()
    const canvas = target.querySelector('canvas')
    const padding = () => document.documentElement.style.getPropertyValue('--display-height')
    expect(canvas.width).toBe(360)
    expect(padding()).toBe('150px')
    width = 1280
    height = 210
    resized([])
    vi.advanceTimersByTime(60)
    resized([])
    expect(padding()).toBe('210px') // measured at once
    vi.advanceTimersByTime(99)
    expect(canvas.width).toBe(360) // still settling
    vi.advanceTimersByTime(1)
    expect(canvas.width).toBe(1280)
    unmount(component)
    component = null
    expect(padding()).toBe('')
  })
})

describe('the mirror: what the dots show, always there as text (not live)', () => {
  test('the group: now playing', () => {
    render({ state: playingHome(), shown: 'LR' })
    expect(mirror().textContent).toBe(
      'Now playing: Example Song by Demo Artist in Living Room + Den + Kitchen',
    )
    expect(mirror().getAttribute('role')).toBe(null)
    expect(mirror().hasAttribute('aria-live')).toBe(false)
  })

  test('a paused group, a station with no song title, a group playing nothing', () => {
    const radio = track({ station: 'Example FM' })
    render({ state: playingHome({ transport: 'PAUSED_PLAYBACK', track: radio }), shown: 'LR' })
    expect(mirror().textContent).toBe('Paused: Example FM in Living Room + Den + Kitchen')
    props.shown = 'PAT'
    flushSync()
    expect(mirror().textContent).toBe('Nothing playing in Patio')
  })

  test('a message, a form, a readout and context lines', () => {
    render({ state: playingHome(), shown: 'LR' })
    display.setContext(['SOURCE: SPOTIFY', 'TO ▶ KITCHEN'])
    flushSync()
    expect(mirror().textContent).toBe('SOURCE: SPOTIFY. TO ▶ KITCHEN')
    display.showValue({ label: 'DEN · BASS', value: 2, min: -10, max: 10, text: '+2' })
    flushSync()
    expect(mirror().textContent).toBe('DEN · BASS: +2')
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    flushSync()
    expect(mirror().textContent).toBe("Patio isn't responding")
    display.openForm({ title: 'RENAME PATIO', value: 'Patio' })
    flushSync()
    expect(mirror().textContent).toBe('RENAME PATIO')
  })

  test('nothing shown: empty', () => {
    render({ state: playingHome() })
    expect(mirror().textContent).toBe('')
  })
})

describe('the status region: news only', () => {
  const pinnedLR = () => render({ state: playingHome(), shown: 'LR', pinned: true })
  const newSong = (extra = {}) =>
    playingHome({ track: { ...SONG, uri: 'x-sonos-spotify:new', title: 'New Song' }, ...extra })

  test('says nothing of what is already playing when the page opens', () => {
    pinnedLR()
    expect(statusRegion().textContent).toBe('')
  })

  test('a notice is said; its expiry says nothing more', () => {
    pinnedLR()
    toast.show("Added to Patio's queue")
    flushSync()
    expect(statusRegion().textContent).toBe("Added to Patio's queue")
    const said = statusRegion().firstElementChild
    vi.advanceTimersByTime(4000)
    flushSync()
    expect(statusRegion().textContent).toBe("Added to Patio's queue")
    expect(statusRegion().firstElementChild).toBe(said) // untouched: nothing new to announce
  })

  test('a track change on a group shown by the route or a touch is said', () => {
    pinnedLR()
    live.set(newSong())
    flushSync()
    expect(statusRegion().textContent).toBe(
      'Now playing: New Song by Demo Artist in Living Room + Den + Kitchen',
    )
  })

  test('so is a transport change', () => {
    pinnedLR()
    live.set(playingHome({ transport: 'PAUSED_PLAYBACK' }))
    flushSync()
    expect(statusRegion().textContent).toMatch(/^Paused: Example Song/)
  })

  test('a rotation tick to another group says nothing', () => {
    const both = playingHome()
    both.groups[0] = { ...both.groups[0], transport: 'PLAYING', track: track({ title: 'Other' }) }
    render({ state: both, shown: 'LR' })
    props.shown = 'PAT' // its turn
    flushSync()
    props.shown = 'LR'
    flushSync()
    expect(statusRegion().textContent).toBe('')
    expect(mirror().textContent).toMatch(/^Now playing: Example Song/)
  })

  test('a track change on a group shown by its turn in the rotation says nothing', () => {
    render({ state: playingHome(), shown: 'LR', pinned: false })
    live.set(newSong())
    flushSync()
    expect(statusRegion().textContent).toBe('')
  })

  test('a group becoming pinned is not news; its next change is', () => {
    render({ state: playingHome(), shown: 'LR', pinned: false })
    props.pinned = true
    flushSync()
    expect(statusRegion().textContent).toBe('')
    live.set(newSong())
    flushSync()
    expect(statusRegion().textContent).toMatch(/^Now playing: New Song/)
  })

  test('an error is an alert, not a status', () => {
    pinnedLR()
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    flushSync()
    expect(alertRegion().textContent).toBe("Patio isn't responding")
    expect(statusRegion().textContent).toBe('')
  })

  test('reconnecting says so', () => {
    render()
    live.setReconnecting(true)
    flushSync()
    expect(target.textContent).toContain('Reconnecting…')
  })
})

describe('DISP and taps on the screen', () => {
  test('DISP cycles the mode, and the mode is remembered', () => {
    render({ state: playingHome(), shown: 'LR' })
    expect(root().dataset.mode).toBe('now')
    keyNamed('Disp').click()
    flushSync()
    expect(root().dataset.mode).toBe('spectrum')
    expect(localStorage.getItem(MODE_KEY)).toBe('spectrum')
    keyNamed('Disp').click()
    keyNamed('Disp').click()
    flushSync()
    expect(root().dataset.mode).toBe('now')
    expect(localStorage.getItem(MODE_KEY)).toBe('now')
  })

  test('DISP off the group (idle, notice, readout, context) does nothing, and stores nothing', () => {
    render({ state: playingHome() })
    keyNamed('Disp').click() // idle
    props.shown = 'LR'
    toast.show('Saved')
    flushSync()
    keyNamed('Disp').click()
    toast.clear()
    display.showValue({ label: 'TAP TEMPO', text: '120' })
    flushSync()
    keyNamed('Disp').click()
    display.reset()
    display.setContext(['SOURCE: SPOTIFY'])
    flushSync()
    keyNamed('Disp').click()
    flushSync()
    expect(display.mode).toBe('now')
    expect(localStorage.getItem(MODE_KEY)).toBe(null)
    expect(toast.text).toBe('')
  })

  test('DISP off the group still dismisses an error', () => {
    render({ state: playingHome() }) // idle under it
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    flushSync()
    keyNamed('Disp').click()
    flushSync()
    expect(toast.text).toBe('')
    expect(display.mode).toBe('now')
  })

  test('DISP and TAP have spoken names', () => {
    render({ state: playingHome(), shown: 'LR' })
    expect(keyNamed('Disp').getAttribute('aria-label')).toBe('Display mode')
    expect(keyNamed('Tap').getAttribute('aria-label')).toBe('Tap tempo')
  })

  test('a tap on the screen off the group (idle, notice, readout, context) does nothing', () => {
    render({ state: playingHome() })
    const screen = target.querySelector('.screen')
    screen.click() // idle
    props.shown = 'LR'
    toast.show('Saved')
    flushSync()
    screen.click()
    toast.clear()
    display.showValue({ label: 'TAP TEMPO', text: '120' })
    flushSync()
    screen.click()
    display.reset()
    display.setContext(['SOURCE: SPOTIFY'])
    flushSync()
    screen.click()
    expect(display.mode).toBe('now')
    expect(toast.text).toBe('')
  })

  test('a tap on the screen cycles too', () => {
    render({ state: playingHome(), shown: 'LR' })
    target.querySelector('.screen').click()
    flushSync()
    expect(display.mode).toBe('spectrum')
  })

  test('an error waits for a tap on the screen, which dismisses it and does not cycle', () => {
    render({ state: playingHome(), shown: 'LR' })
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    flushSync()
    target.querySelector('.screen').click()
    flushSync()
    expect(toast.text).toBe('')
    expect(display.mode).toBe('now')
  })

  test('DISP dismisses an error too: the TV has no touch screen', () => {
    render({ state: playingHome(), shown: 'LR' })
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    flushSync()
    keyNamed('Disp').click()
    expect(toast.text).toBe('')
    expect(display.mode).toBe('now')
  })
})

describe('TAP', () => {
  const SENT = 1_800_000_000 // the hub's clock when it sent the state (epoch s)

  test("four taps 500 ms apart send 120 bpm and when the last fell, by the hub's clock", () => {
    render({ state: playingHome(), shown: 'LR', sentAt: SENT })
    for (let i = 0; i < 4; i++) {
      if (i) vi.advanceTimersByTime(500)
      keyNamed('Tap').click()
    }
    // The state came at T0, sent at hub time SENT; the last tap was 1.5 s later.
    expect(api.tapBeat).toHaveBeenCalledOnce()
    expect(api.tapBeat).toHaveBeenCalledWith('LR', 120, SENT + 1.5)
    flushSync()
    expect(display.value).toMatchObject({ label: 'TAP TEMPO', text: '120' })
  })

  test("from a hub that didn't say its clock, the group's reading time stands in", () => {
    // position_at 1000: the reading's time, taken as when the state came.
    render({ state: playingHome(), shown: 'LR' })
    for (let i = 0; i < 4; i++) {
      if (i) vi.advanceTimersByTime(500)
      keyNamed('Tap').click()
    }
    expect(api.tapBeat).toHaveBeenCalledWith('LR', 120, 1001.5)
  })

  test("a tap's time is its event's, not when its handler ran", () => {
    render({ state: playingHome(), shown: 'LR', sentAt: SENT })
    const tap = keyNamed('Tap')
    const now = Date.now()
    for (let i = 0; i < 4; i++) {
      const event = new MouseEvent('click', { bubbles: true })
      // 500 ms apart by the events, though no time passes for the handler; the last one now.
      const at = now - 1500 + 500 * i
      Object.defineProperty(event, 'timeStamp', { value: at - performance.timeOrigin })
      tap.dispatchEvent(event)
    }
    expect(api.tapBeat).toHaveBeenCalledWith('LR', 120, SENT)
  })

  test('a group with no position still gets the tempo; with no hub time, nothing goes', () => {
    const unread = { position_s: null, position_at: null }
    render({ state: playingHome(unread), shown: 'LR', sentAt: SENT })
    for (let i = 0; i < 4; i++) {
      if (i) vi.advanceTimersByTime(500)
      keyNamed('Tap').click()
    }
    expect(api.tapBeat).toHaveBeenCalledWith('LR', 120, SENT + 1.5)
    vi.mocked(api.tapBeat).mockClear()
    live.set(playingHome(unread)) // and no sentAt
    flushSync()
    vi.advanceTimersByTime(500)
    keyNamed('Tap').click()
    expect(display.value).toMatchObject({ label: 'TAP TEMPO', text: '120' })
    expect(api.tapBeat).not.toHaveBeenCalled()
  })

  test('three taps send nothing', () => {
    render({ state: playingHome(), shown: 'LR' })
    for (let i = 0; i < 3; i++) {
      vi.advanceTimersByTime(500)
      keyNamed('Tap').click()
    }
    expect(api.tapBeat).not.toHaveBeenCalled()
  })

  test('taps on another track start a new run', () => {
    render({ state: playingHome(), shown: 'LR' })
    for (let i = 0; i < 2; i++) {
      vi.advanceTimersByTime(500)
      keyNamed('Tap').click()
    }
    live.set(playingHome({ track: { ...SONG, uri: 'x-sonos-spotify:other' } }))
    flushSync()
    for (let i = 0; i < 2; i++) {
      vi.advanceTimersByTime(500)
      keyNamed('Tap').click()
    }
    expect(api.tapBeat).not.toHaveBeenCalled()
  })

  test('off without a track URI, and with no group', () => {
    render({ state: playingHome({ track: track({ title: 'Line-In' }) }), shown: 'LR' })
    expect(keyNamed('Tap').disabled).toBe(true)
    props.shown = null
    flushSync()
    expect(keyNamed('Tap').disabled).toBe(true)
  })

  test('a refused beat is said', async () => {
    vi.mocked(api.tapBeat).mockRejectedValue(new ApiError(409, 'no_track'))
    render({ state: playingHome(), shown: 'LR' })
    for (let i = 0; i < 4; i++) {
      vi.advanceTimersByTime(500)
      keyNamed('Tap').click()
    }
    await vi.waitFor(() => expect(toast.text).toBe('Nothing is playing to tap along to'))
  })
})

describe('the key row', () => {
  /** The app's selector keys, as App passes them: two here. */
  const selector = createRawSnippet(() => ({
    render: () => '<span><button class="page">Rooms</button><button class="page">Setup</button></span>',
  }))
  const legends = () => [...root().querySelectorAll('button')].map((b) => b.textContent.trim())
  const pages = () => target.querySelector('nav')

  test("the selector keys passed in lead the row, in a nav of the pages; DISP and TAP follow", () => {
    render({ state: playingHome(), shown: 'LR', selector })
    expect(legends()).toEqual(['Rooms', 'Setup', 'Disp', 'Tap'])
    expect(pages().getAttribute('aria-label')).toBe('Pages')
    expect(pages().parentElement).toBe(keyNamed('Disp').closest('.keys'))
    expect(pages().contains(keyNamed('Disp'))).toBe(false)
  })

  test('none passed: no nav, only DISP and TAP', () => {
    render({ state: playingHome(), shown: 'LR' })
    expect(pages()).toBeNull()
    expect(legends()).toEqual(['Disp', 'Tap'])
  })

  test('a form open: CANCEL and SAVE take the place of DISP and TAP; the selector keys stay', () => {
    render({ selector })
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave() {} })
    flushSync()
    expect(legends()).toEqual(['Rooms', 'Setup', 'Cancel', 'Save'])
  })

  test("an error in the form's title line leaves focus on a selector key: it is the page's", () => {
    render({ selector })
    display.openForm({ title: 'PASTE ADDRESS', onSave() {} })
    flushSync()
    keyNamed('Setup').focus()
    display.refuse(new ApiError(422, 'spotify_login', null, null, 'Not that address.'))
    flushSync()
    expect(document.activeElement).toBe(keyNamed('Setup'))
  })
})

describe('a form in the display', () => {
  const entry = () => target.querySelector('input.entry')

  function type(text) {
    entry().value = text
    entry().dispatchEvent(new Event('input', { bubbles: true }))
  }

  const key = (name) =>
    entry().dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }))

  test('its real input, labelled with the title, holds the value and has focus', () => {
    render()
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', maxLength: 30 })
    flushSync()
    expect(root().dataset.layer).toBe('form')
    expect(entry().getAttribute('aria-label')).toBe('RENAME PATIO')
    expect(entry().value).toBe('Patio')
    expect(entry().maxLength).toBe(30)
    expect(document.activeElement).toBe(entry())
    expect(keyNamed('Cancel')).toBeTruthy()
    expect(keyNamed('Save')).toBeTruthy()
    expect(keyNamed('Disp')).toBeUndefined()
  })

  test('typing goes to onInput; Enter and SAVE go to onSave', () => {
    const onInput = vi.fn()
    const onSave = vi.fn()
    render()
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onInput, onSave })
    flushSync()
    type('Garden')
    expect(onInput).toHaveBeenCalledWith('Garden')
    key('Enter')
    expect(onSave).toHaveBeenLastCalledWith('Garden')
    keyNamed('Save').click()
    expect(onSave).toHaveBeenCalledTimes(2)
  })

  test('Enter and Escape while an IME is composing are left to the IME', () => {
    const onSave = vi.fn()
    const onCancel = vi.fn()
    render()
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave, onCancel })
    flushSync()
    for (const name of ['Enter', 'Escape']) {
      entry().dispatchEvent(
        new KeyboardEvent('keydown', { key: name, isComposing: true, bubbles: true }),
      )
      const legacy = new KeyboardEvent('keydown', { key: name, bubbles: true })
      Object.defineProperty(legacy, 'keyCode', { value: 229 })
      entry().dispatchEvent(legacy)
    }
    flushSync()
    expect(onSave).not.toHaveBeenCalled()
    expect(onCancel).not.toHaveBeenCalled()
    expect(display.form).not.toBe(null)
  })

  test('CANCEL and Escape close it and tell onCancel; focus goes back', () => {
    const opener = document.createElement('button')
    document.body.append(opener)
    opener.focus()
    const onCancel = vi.fn()
    render()
    display.openForm({ title: 'SEARCH SPOTIFY', kind: 'search', onCancel })
    flushSync()
    expect(document.activeElement).toBe(entry())
    expect(entry().type).toBe('search')
    keyNamed('Cancel').click()
    flushSync()
    expect(onCancel).toHaveBeenCalledOnce()
    expect(entry()).toBe(null)
    expect(document.activeElement).toBe(opener)

    display.openForm({ title: 'SEARCH SPOTIFY', kind: 'search', onCancel })
    flushSync()
    key('Escape')
    flushSync()
    expect(onCancel).toHaveBeenCalledTimes(2)
    opener.remove()
  })

  test('SAVE is off when the form has no onSave', () => {
    render()
    display.openForm({ title: 'NOTE', onInput() {} })
    flushSync()
    expect(keyNamed('Save').disabled).toBe(true)
    step()
    expect(lastCall(frames.formFrame)[1]).toMatchObject({ title: 'NOTE', save: null })
  })

  test("a search's SAVE reads ENTER: it searches at once", () => {
    const onSave = vi.fn()
    render()
    display.openForm({ title: 'SEARCH SPOTIFY', kind: 'search', onSave })
    flushSync()
    expect(keyNamed('Save')).toBeUndefined()
    keyNamed('Enter').click()
    expect(onSave).toHaveBeenCalledWith('')
    step()
    expect(lastCall(frames.formFrame)[1]).toMatchObject({ title: 'SEARCH SPOTIFY', save: 'Enter' })
  })

  test('a search is typed without capitals or corrections, in a search landmark', () => {
    render()
    display.openForm({ title: 'SEARCH SPOTIFY', kind: 'search', onInput() {} })
    flushSync()
    expect(entry().type).toBe('search')
    expect(entry().getAttribute('autocapitalize')).toBe('off')
    expect(entry().getAttribute('autocorrect')).toBe('off')
    expect(entry().getAttribute('enterkeyhint')).toBe('search')
    expect(entry().closest('[role=search]')).not.toBe(null)
  })

  test('so is an address (url), which is no search', () => {
    render()
    display.openForm({ title: 'PASTE ADDRESS', kind: 'url', onSave() {} })
    flushSync()
    expect(entry().type).toBe('url')
    expect(entry().getAttribute('autocapitalize')).toBe('off')
    expect(entry().getAttribute('autocorrect')).toBe('off')
    expect(entry().closest('[role=search]')).toBe(null)
  })

  test('plain text (a name) keeps its capitals, without corrections', () => {
    render()
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave() {} })
    flushSync()
    expect(entry().type).toBe('text')
    expect(entry().hasAttribute('autocapitalize')).toBe(false)
    expect(entry().getAttribute('autocorrect')).toBe('off')
    expect(entry().getAttribute('enterkeyhint')).toBe('done')
  })

  test('a busy form (its save under way): its title ends …, SAVE is off; Enter too', () => {
    const onSave = vi.fn()
    render()
    display.openForm({ title: 'RENAME PATIO', value: 'Garden', onSave })
    flushSync()
    display.setBusy(display.form, true)
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].title).toBe('RENAME PATIO…')
    expect(mirror().textContent).toBe('RENAME PATIO…')
    expect(keyNamed('Save').getAttribute('aria-disabled')).toBe('true')
    expect(keyNamed('Save').classList.contains('off')).toBe(true) // it looks off
    keyNamed('Save').click()
    const entry = target.querySelector('input.entry')
    entry.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    expect(onSave).not.toHaveBeenCalled()
    display.setBusy(display.form, false)
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].title).toBe('RENAME PATIO')
    expect(keyNamed('Save').getAttribute('aria-disabled')).toBe('false')
    expect(keyNamed('Save').classList.contains('off')).toBe(false)
  })

  test('a form opens with its value selected: typing replaces it', () => {
    render()
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave() {} })
    flushSync()
    const entry = target.querySelector('input.entry')
    expect(document.activeElement).toBe(entry)
    expect([entry.selectionStart, entry.selectionEnd]).toEqual([0, 5])
  })

  test('a new form starts from its own value', () => {
    render()
    display.openForm({ title: 'A', value: 'one' })
    flushSync()
    type('changed')
    display.openForm({ title: 'B', value: 'two' })
    flushSync()
    expect(entry().value).toBe('two')
  })
})

describe('a message while a form is open (T7 ruling)', () => {
  const entry = () => target.querySelector('input.entry')
  const REFUSED = "That isn't the address Spotify sent you to."
  const refusal = () => new ApiError(422, 'spotify_login', null, null, REFUSED)
  /** The form's own save, refused (as SpotifyConnect says it). */
  const refuse = () => display.refuse(refusal())

  function type(text) {
    entry().value = text
    entry().dispatchEvent(new Event('input', { bubbles: true }))
    flushSync()
  }

  /** The form is open with "not an address" typed, and a save of it has just been refused. */
  function refusedPaste(onInput = () => {}) {
    render()
    display.openForm({ title: 'PASTE ADDRESS', onInput, onSave() {} })
    flushSync()
    type('not an address')
    refuse()
    flushSync()
    step()
  }

  test("takes the form's title line; the form, its text and its focus stay", () => {
    refusedPaste()
    expect(root().dataset.layer).toBe('form')
    expect(entry().value).toBe('not an address')
    expect(document.activeElement).toBe(entry())
    expect(lastCall(frames.formFrame)[1]).toMatchObject({
      title: 'PASTE ADDRESS',
      message: { text: REFUSED, kind: 'error' },
      save: 'Save',
    })
    expect(frames.messageFrame).not.toHaveBeenCalled()
  })

  test('is said as an alert, is in the mirror, and marks the field invalid', () => {
    refusedPaste()
    expect(alertRegion().textContent).toBe(REFUSED)
    expect(mirror().textContent).toBe(REFUSED)
    expect(entry().getAttribute('aria-invalid')).toBe('true')
  })

  test('its age pages it, and it flashes unless motion is reduced', () => {
    refusedPaste()
    vi.advanceTimersByTime(3000)
    step()
    expect(lastCall(frames.formFrame)[1]).toMatchObject({ age: 3, flash: true })
  })

  test('typing again clears it; the keystroke still goes to onInput', () => {
    const onInput = vi.fn()
    refusedPaste(onInput)
    type('http://127.0.0.1:8888/callback?code=x')
    step()
    expect(toast.text).toBe('')
    expect(lastCall(frames.formFrame)[1].message).toBe(null)
    expect(entry().getAttribute('aria-invalid')).toBe(null)
    expect(mirror().textContent).toBe('PASTE ADDRESS')
    expect(onInput).toHaveBeenLastCalledWith('http://127.0.0.1:8888/callback?code=x')
  })

  test('a tap on the dots clears it, and leaves focus in the field', () => {
    refusedPaste()
    target.querySelector('.screen').click()
    flushSync()
    expect(toast.text).toBe('')
    expect(display.form).not.toBe(null)
    expect(document.activeElement).toBe(entry())
  })

  test('a tap that clears it clears the refusal: the same words later leave the field', () => {
    refusedPaste()
    target.querySelector('.screen').click()
    flushSync()
    expect(display.refusal).toBe(null)
    toast.report(refusal()) // the same words, from elsewhere
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].message).toMatchObject({ text: REFUSED })
    expect(entry().getAttribute('aria-invalid')).toBe(null)
  })

  test("the page asks for focus in the form's field (focusForm): it takes it", () => {
    const elsewhere = document.createElement('button')
    document.body.append(elsewhere)
    render()
    display.openForm({ title: 'RENAME PATIO', value: 'Kitchen', onSave() {} })
    flushSync()
    elsewhere.focus()
    display.focusForm()
    flushSync()
    expect(document.activeElement).toBe(entry())
    elsewhere.remove()
  })

  test('saved with the SAVE key: the error puts focus back in the field', () => {
    render()
    display.openForm({ title: 'PASTE ADDRESS', onSave() {} })
    flushSync()
    keyNamed('Save').focus() // a click or a remote's OK on the key
    refuse()
    flushSync()
    expect(document.activeElement).toBe(entry())
  })

  test('focus elsewhere on the page is left there', () => {
    const elsewhere = document.createElement('button')
    document.body.append(elsewhere)
    render()
    display.openForm({ title: 'PASTE ADDRESS', onSave() {} })
    flushSync()
    elsewhere.focus()
    refuse()
    flushSync()
    expect(document.activeElement).toBe(elsewhere)
    elsewhere.remove()
  })

  test('an error already showing as the form opens stays under the form', () => {
    render()
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave() {} })
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].message).toBe(null)
    expect(mirror().textContent).toBe('RENAME PATIO')
  })

  test('one under the form is dismissed by typing, or by a tap on the dots', () => {
    render()
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave() {} })
    flushSync()
    type('Garden')
    expect(toast.text).toBe('')
    toast.report(new ApiError(503, 'unreachable', 'Den'))
    display.openForm({ title: 'RENAME DEN', value: 'Den', onSave() {} })
    flushSync()
    target.querySelector('.screen').click()
    expect(toast.text).toBe('')
  })

  test('one that has held its time goes as a form opens', () => {
    render()
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    vi.advanceTimersByTime(4000)
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave() {} })
    flushSync()
    expect(toast.text).toBe('')
    expect(alertRegion().textContent).toBe('')
  })

  test('the same error under the form, then the save refused for it: shown and said', () => {
    render()
    toast.report(refusal()) // e.g. the last try, before the form opened again
    display.openForm({ title: 'PASTE ADDRESS', onSave() {} })
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].message).toBe(null)
    const said = alertRegion().firstElementChild
    refuse()
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].message).toEqual({ text: REFUSED, kind: 'error' })
    expect(alertRegion().textContent).toBe(REFUSED)
    expect(alertRegion().firstElementChild).not.toBe(said) // a new node: said again
    expect(entry().getAttribute('aria-invalid')).toBe('true')
  })

  test('the same error under the form, said again from elsewhere: shown too', () => {
    render()
    toast.report(new ApiError(503, 'unreachable', 'Patio'))
    display.openForm({ title: 'SEARCH SPOTIFY', kind: 'search', onSave() {} })
    flushSync()
    toast.report(new ApiError(503, 'unreachable', 'Patio')) // a Play next that failed
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].message).toMatchObject({ kind: 'error' })
  })

  test('the same refusal again puts focus back in the field again', () => {
    render()
    display.openForm({ title: 'PASTE ADDRESS', onSave() {} })
    flushSync()
    refuse()
    flushSync()
    keyNamed('Save').focus()
    refuse()
    flushSync()
    expect(document.activeElement).toBe(entry())
  })

  test("an error that isn't the form's refusal shows, but doesn't mark the field", () => {
    render()
    display.openForm({ title: 'SEARCH SPOTIFY', kind: 'search', onSave() {} })
    flushSync()
    toast.report(new ApiError(503, 'unreachable', 'Patio')) // a Play next that failed
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].message).toMatchObject({ kind: 'error' })
    expect(entry().getAttribute('aria-invalid')).toBe(null)
  })

  test('a notice takes the title line for its time; the field is not marked, typing keeps it', () => {
    render()
    display.openForm({ title: 'SEARCH SPOTIFY', kind: 'search', onSave() {} })
    toast.show("Added to Living Room's queue")
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1]).toMatchObject({
      message: { text: "Added to Living Room's queue", kind: 'notice' },
      flash: true,
    })
    expect(mirror().textContent).toBe("Added to Living Room's queue")
    expect(entry().getAttribute('aria-invalid')).toBe(null)
    type('demo')
    expect(toast.text).toBe("Added to Living Room's queue")
    vi.advanceTimersByTime(4000)
    flushSync()
    step()
    expect(lastCall(frames.formFrame)[1].message).toBe(null)
    expect(mirror().textContent).toBe('SEARCH SPOTIFY')
  })

  test('once the form closes, a remaining error shows as a message', () => {
    refusedPaste()
    display.cancelForm()
    flushSync()
    step()
    expect(root().dataset.layer).toBe('message')
    expect(toast.text).toBe(REFUSED)
  })
})
