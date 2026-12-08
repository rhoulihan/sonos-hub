import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, group, home } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { controls } from '../lib/controls.svelte.js'
import { display } from '../lib/display.svelte.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import roomCardSource from './RoomCard.svelte?raw'
import Rooms from './Rooms.svelte'

// A channel strip's CONTROLS: the room settings, sliding open inside the strip (RoomCard and
// RoomControls), one strip at a time. The placeholder home: CH 1 is Living Room + Den + Kitchen
// (led by Living Room), CH 2 is Patio alone.

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getRoomSettings: vi.fn(),
  updateRoomSettings: vi.fn(),
}))

const FLAT = {
  bass: 0,
  treble: 0,
  loudness: true,
  balance: 0,
  status_light: true,
  buttons_locked: false,
}
// As a hub that offers autoplay reads it (gateway.AUTOPLAY_VERIFIED).
const LINE_IN = {
  name: 'Audio Component',
  level: 4,
  autoplay_room_uuid: null,
  autoplay_volume: null,
  autoplay_include_linked: false,
  autoplay_stored_volume: 40,
}
// As one that doesn't yet: autoplay is not read.
const UNREAD = {
  autoplay_room_uuid: null,
  autoplay_volume: null,
  autoplay_include_linked: null,
  autoplay_stored_volume: null,
}
// What each room's speaker has, as the hub reads it.
let speakers

let target
let component
let live

function render(state = home()) {
  live = fakeLive(state)
  component = mount(Rooms, { target, props: { live } })
  flushSync()
}

/** Let pending requests resolve and the page redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const text = (element) => element.textContent.replace(/\s+/g, ' ').trim()
const strips = () => [...target.querySelectorAll('article')]
/** The strip of the group `name` leads: its tape reads "CH <n> · <name>[ · <others>]". */
const strip = (name) =>
  strips().find((a) => new RegExp(`^CH \\d+ · ${name}( · |$)`).test(text(a.querySelector('h2'))))
/** A strip's CONTROLS key. */
const controlsKey = (name) =>
  [...strip(name).querySelectorAll('button')].find((b) => text(b) === 'Controls')
const expanded = (name) => controlsKey(name).getAttribute('aria-expanded') === 'true'
/** The open (or closing) panel of a strip, or null. */
const panel = (name) => strip(name)?.querySelector('[role="region"]') ?? null
/** The room picker's keys in the panel of a strip. */
const picker = (name) => [...panel(name).querySelectorAll('button[aria-pressed]')]
const pickKey = (name, room) => picker(name).find((b) => text(b) === room)
const picked = (name) =>
  picker(name)
    .filter((b) => b.getAttribute('aria-pressed') === 'true')
    .map(text)
const button = (name) =>
  [...target.querySelectorAll('button')].find(
    (b) => (b.getAttribute('aria-label') ?? text(b)) === name,
  )
/** Its accessible name: its aria-label, its <label>, or the name printed on it (a toggle). */
const nameOf = (element) =>
  element.getAttribute('aria-label') ??
  (element.labels?.length
    ? text(element.labels[0])
    : text(element.querySelector('.name') ?? element))
/** The control in the panels with this name: a knob, a fader, a switch, a field. */
const control = (name) =>
  [
    ...target.querySelectorAll(
      '[role="region"] [role="slider"], [role="region"] [role="switch"], [role="region"] input, [role="region"] select',
    ),
  ].find((element) => nameOf(element) === name) ?? null
/** A control's value, as a string: a knob's aria-valuenow, a field's or fader's value. */
const valueOf = (element) =>
  element.tagName === 'DIV' ? element.getAttribute('aria-valuenow') : element.value
/** Whether a switch is on. */
const on = (element) => element.getAttribute('aria-checked') === 'true'
const heading = (name) =>
  [...target.querySelectorAll('[role="region"] h3')].find((h) => text(h) === name) ?? null
const alert = () => text(target.querySelector('[role="region"] [role="alert"]'))
const sent = () => api.updateRoomSettings.mock.calls
const ledLit = (key) => key.querySelector('.led').classList.contains('on')

// A knob turned by a finger: held at y = 100 px, then moved; 160 px of drag cover its range.
let held = null
function grab(knob) {
  const at = (name) => Number(knob.getAttribute(name))
  const range = at('aria-valuemax') - at('aria-valuemin')
  held = { knob, from: at('aria-valuenow'), px: 160 / range, y: 100 }
  pointer('pointerdown')
}
/** Move the held knob to `value`. */
function turn(value) {
  held.y = 100 - (value - held.from) * held.px
  pointer('pointermove')
}
function letGo() {
  pointer('pointerup')
  held = null
}
function pointer(type) {
  held.knob.dispatchEvent(new PointerEvent(type, { clientY: held.y, pointerId: 1, bubbles: true }))
  flushSync()
}

/** A knob turned to `value` and let go, or a fader moved there and let go. */
function slide(element, value) {
  if (element.tagName === 'DIV') {
    grab(element)
    turn(value)
    letGo()
    return
  }
  element.value = String(value)
  element.dispatchEvent(new Event('input', { bubbles: true }))
  element.dispatchEvent(new Event('change', { bubbles: true }))
  flushSync()
}

function press(element, key) {
  element.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
  element.dispatchEvent(new KeyboardEvent('keyup', { key, bubbles: true }))
  flushSync()
}

function click(element) {
  element.click()
  flushSync()
}

function pick(select, value) {
  select.value = value
  select.dispatchEvent(new Event('change', { bubbles: true }))
  flushSync()
}

function type(input, value) {
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

/** The home with Den out of Living Room's group, on its own. */
function withoutDen() {
  const state = home()
  state.groups = [group('PAT', ['PAT']), group('LR', ['LR', 'KIT']), group('DEN', ['DEN'])]
  return state
}

/** CONTROLS on the strip of the group `name` leads, and its reads answered. */
async function open(name) {
  click(controlsKey(name))
  await settle()
}

/** CONTROLS again: the strip's panel closes. */
async function close(name) {
  click(controlsKey(name))
  await settle()
}

/** Pick `room` in the open panel of the strip `name` leads. */
async function choose(name, room) {
  click(pickKey(name, room))
  await settle()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  display.reset()
  controls.reset()
  speakers = {
    PAT: { ...FLAT, line_in: { ...LINE_IN } },
    KIT: { ...FLAT, line_in: { ...LINE_IN } },
    DEN: { ...FLAT, line_in: null },
    LR: { ...FLAT, line_in: null },
  }
  api.getRoomSettings
    .mockReset()
    .mockImplementation(async (uuid) => structuredClone(speakers[uuid]))
  api.updateRoomSettings.mockReset().mockResolvedValue(null)
})

afterEach(() => {
  if (component) unmount(component)
  component = null
  target.remove()
  held = null
  display.reset()
  controls.reset()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('the CONTROLS key', () => {
  test('on every strip with a group, named for its rooms, its LED off and closed', () => {
    render()
    expect(controlsKey('Living Room').getAttribute('aria-label')).toBe(
      'Room controls for Living Room + Den + Kitchen',
    )
    expect(controlsKey('Patio').getAttribute('aria-label')).toBe('Room controls for Patio')
    for (const name of ['Living Room', 'Patio']) {
      expect(expanded(name)).toBe(false)
      expect(ledLit(controlsKey(name))).toBe(false)
      expect(panel(name)).toBeNull()
    }
    expect(api.getRoomSettings).not.toHaveBeenCalled() // read only on opening
  })

  test('opens the panel inside its strip, LED lit, and again closes it', async () => {
    render()
    await open('Patio')
    expect(expanded('Patio')).toBe(true)
    expect(ledLit(controlsKey('Patio'))).toBe(true)
    const region = panel('Patio')
    expect(strip('Patio').contains(region)).toBe(true)
    expect(controlsKey('Patio').getAttribute('aria-controls')).toBe(region.id)
    expect(region.closest('dialog')).toBeNull() // inline: no modal, nothing dimmed
    expect(target.querySelector('dialog[open]')).toBeNull()
    expect(control('Bass')).not.toBeNull()

    await close('Patio')
    expect(expanded('Patio')).toBe(false)
    expect(ledLit(controlsKey('Patio'))).toBe(false)
    expect(panel('Patio')?.classList.contains('open') ?? false).toBe(false)
  })

  test('the panel is a region named by its strip\'s tape: "CH 2 · Patio"', async () => {
    render()
    await open('Patio')
    const tape = target.querySelector(`#${panel('Patio').getAttribute('aria-labelledby')}`)
    expect(tape).toBe(strip('Patio').querySelector('h2'))
    expect(text(tape)).toBe('CH 2 · Patio')
  })

  test('slides closed: drawn for 200 ms more, then gone', async () => {
    render()
    await open('Patio')
    vi.useFakeTimers()
    click(controlsKey('Patio'))
    expect(panel('Patio').classList.contains('open')).toBe(false)
    expect(control('Bass')).not.toBeNull() // still sliding
    await vi.advanceTimersByTimeAsync(199)
    expect(control('Bass')).not.toBeNull()
    await vi.advanceTimersByTimeAsync(1)
    expect(panel('Patio')).toBeNull()
  })

  test('under reduced motion, no slide: closed at once', async () => {
    vi.stubGlobal('matchMedia', (query) => ({
      matches: query === '(prefers-reduced-motion: reduce)',
    }))
    render()
    await open('Patio')
    expect(panel('Patio').classList.contains('open')).toBe(true)
    click(controlsKey('Patio'))
    expect(panel('Patio')).toBeNull()
  })

  test('one strip open at a time: opening another closes the first', async () => {
    render()
    await open('Patio')
    await open('Living Room')
    expect(expanded('Living Room')).toBe(true)
    expect(expanded('Patio')).toBe(false)
    expect(ledLit(controlsKey('Patio'))).toBe(false)
    expect(panel('Patio')?.classList.contains('open') ?? false).toBe(false)
    expect(panel('Living Room').classList.contains('open')).toBe(true)
    expect(controls.open).toBe('LR')
  })

  test('focus moves into the panel as it opens', async () => {
    render()
    controlsKey('Patio').focus()
    await open('Patio')
    expect(document.activeElement).toBe(panel('Patio'))
  })

  test('Escape anywhere in the panel closes it, and focus is back on CONTROLS', async () => {
    render()
    await open('Patio')
    const bass = control('Bass')
    bass.focus()
    press(bass, 'Escape')
    await settle()
    expect(expanded('Patio')).toBe(false)
    expect(document.activeElement).toBe(controlsKey('Patio'))
  })

  test('Escape on CONTROLS closes its panel too', async () => {
    render()
    await open('Patio')
    controlsKey('Patio').focus()
    press(controlsKey('Patio'), 'Escape')
    await settle()
    expect(expanded('Patio')).toBe(false)
    expect(document.activeElement).toBe(controlsKey('Patio'))
  })

  test('read afresh at each opening', async () => {
    render()
    await open('Patio')
    await close('Patio')
    speakers.PAT.bass = 5
    await open('Patio')
    expect(api.getRoomSettings).toHaveBeenCalledTimes(2)
    expect(valueOf(control('Bass'))).toBe('5')
  })

  test("off while the strip's coordinator is offline", () => {
    render(home({ rooms: { LR: { online: false } } }))
    expect(controlsKey('Living Room').disabled).toBe(true)
    expect(controlsKey('Patio').disabled).toBe(false)
  })

  test('a room going offline while open: the panel stays, and says why a change fails', async () => {
    render()
    await open('Patio')
    live.set(home({ rooms: { PAT: { online: false } } }))
    flushSync()
    expect(expanded('Patio')).toBe(true)
    expect(controlsKey('Patio').disabled).toBe(false) // it can still close the panel
    api.updateRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    api.getRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    click(control('Loudness'))
    await settle()
    expect(text(panel('Patio'))).toContain("Patio isn't responding. Try again")
    await close('Patio')
    expect(controlsKey('Patio').disabled).toBe(true)
  })
})

describe('the group changing', () => {
  test("a group dissolving while open closes its panel (its leader joined another's)", async () => {
    render()
    await open('Patio')
    const state = home()
    state.groups = [group('LR', ['LR', 'DEN', 'KIT', 'PAT'])]
    live.set(state)
    flushSync()
    expect(strip('Patio')).toBeUndefined()
    expect(controls.open).toBe(null)
    expect(expanded('Living Room')).toBe(false)
    expect(panel('Living Room')).toBeNull()

    live.set(home()) // Patio on its own again: its strip comes back closed
    flushSync()
    expect(expanded('Patio')).toBe(false)
    expect(panel('Patio')).toBeNull()
  })

  test('its leader leaving every group (offline, out of the topology) closes it', async () => {
    render()
    await open('Patio')
    const state = home({ rooms: { PAT: { online: false } } })
    state.groups = state.groups.filter((g) => g.coordinator_uuid !== 'PAT')
    live.set(state)
    flushSync()
    expect(controls.open).toBe(null)
    expect(panel('Patio')).toBeNull()
  })

  test('a group that changes keeps its panel open on its leader', async () => {
    render()
    await open('Living Room')
    const state = home()
    state.groups = [group('PAT', ['PAT']), group('LR', ['LR']), group('DEN', ['DEN', 'KIT'])]
    live.set(state)
    await settle()
    expect(expanded('Living Room')).toBe(true)
    expect(picker('Living Room')).toEqual([]) // one room now: no picker
    expect(valueOf(control('Bass'))).toBe('0')
    expect(expanded('Den')).toBe(false)
  })
})

describe('Escape', () => {
  /** An Escape keydown on `element` that can be cancelled; the event, once dispatched. */
  function escape(element) {
    const event = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    element.dispatchEvent(event)
    flushSync()
    return event
  }

  test('one the panel takes (on a knob, on CONTROLS) goes no further: its default is prevented', async () => {
    render()
    await open('Patio')
    const bass = control('Bass')
    bass.focus()
    expect(escape(bass).defaultPrevented).toBe(true)
    expect(expanded('Patio')).toBe(false)
    await open('Patio')
    controlsKey('Patio').focus()
    expect(escape(controlsKey('Patio')).defaultPrevented).toBe(true)
    expect(expanded('Patio')).toBe(false)
  })

  test("in the line-in's Name field it is the field's: the panel stays open", async () => {
    render()
    await open('Patio')
    const name = control('Name')
    name.focus()
    expect(escape(name).defaultPrevented).toBe(false)
    expect(expanded('Patio')).toBe(true)
    expect(document.activeElement).toBe(name)
  })

  test("in the Autoplay room list it is the list's: the panel stays open", async () => {
    render()
    await open('Patio')
    click(button('Autoplay'))
    const list = control('Autoplay room')
    list.focus()
    expect(escape(list).defaultPrevented).toBe(false)
    expect(expanded('Patio')).toBe(true)
    expect(document.activeElement).toBe(list)
  })

  test('none while it is closed: an Escape on CONTROLS is left alone', () => {
    render()
    expect(escape(controlsKey('Patio')).defaultPrevented).toBe(false)
  })
})

describe('closed by a change in the house, with focus inside', () => {
  const tape = (name) => strip(name).querySelector('h2')

  test("each strip's tape can take focus (not by Tab)", () => {
    render()
    for (const name of ['Living Room', 'Patio']) {
      expect(tape(name).getAttribute('tabindex')).toBe('-1')
    }
  })

  test("its leader leaving every group: focus on the strip's tape, not the page", async () => {
    render()
    await open('Patio')
    control('Bass').focus()
    const state = home({ rooms: { PAT: { online: false } } })
    state.groups = state.groups.filter((g) => g.coordinator_uuid !== 'PAT')
    live.set(state)
    await settle()
    expect(panel('Patio')).toBeNull()
    expect(document.activeElement).toBe(tape('Patio'))
  })

  test('its group dissolving: focus on the tape of the strip its leader joined', async () => {
    render()
    await open('Patio')
    control('Bass').focus()
    const state = home()
    state.groups = [group('LR', ['LR', 'DEN', 'KIT', 'PAT'])]
    live.set(state)
    await settle()
    expect(strip('Patio')).toBeUndefined()
    expect(document.activeElement).toBe(tape('Living Room'))
  })

  test('focus outside the panel stays where it is', async () => {
    render()
    await open('Patio')
    controlsKey('Living Room').focus()
    const state = home({ rooms: { PAT: { online: false } } })
    state.groups = state.groups.filter((g) => g.coordinator_uuid !== 'PAT')
    live.set(state)
    await settle()
    expect(document.activeElement).toBe(controlsKey('Living Room'))
  })

  test('a group that changes keeps its panel open, and focus in it', async () => {
    render()
    await open('Living Room')
    const bass = control('Bass')
    bass.focus()
    const state = home()
    state.groups = [group('PAT', ['PAT']), group('LR', ['LR', 'KIT']), group('DEN', ['DEN'])]
    live.set(state)
    await settle()
    expect(expanded('Living Room')).toBe(true)
    expect(panel('Living Room').contains(document.activeElement)).toBe(true)
  })
})

describe('the drawer', () => {
  /** A rule of RoomCard's stylesheet, by its selector. */
  const rule = (selector) => {
    const at = roomCardSource.indexOf(`  ${selector} {`)
    expect(at, selector).toBeGreaterThan(0)
    return roomCardSource.slice(at, roomCardSource.indexOf('}', at))
  }

  test('closing (not open) it takes no taps, and once the slide ends it is hidden', () => {
    const closed = rule('.drawer')
    expect(closed).toMatch(/pointer-events: none;/)
    expect(closed).toMatch(/visibility: hidden;/)
    expect(closed).toMatch(/visibility 0s linear 200ms/) // hidden as the slide ends, not before
    const opened = rule('.drawer.open')
    expect(opened).toMatch(/pointer-events: auto;/)
    expect(opened).toMatch(/visibility: visible;/)
    expect(opened).toMatch(/transition-delay: 0s;/) // shown at once, so focus can go in
  })

  test('focused, a subtle ring inside its edge', () => {
    const ring = rule('.drawer:focus')
    expect(ring).not.toMatch(/outline: none/)
    expect(ring).toMatch(/outline: 1px solid var\(--[a-z-]+\);/)
    expect(ring).toMatch(/outline-offset: -1px;/)
  })
})

describe('leaving the page', () => {
  test('closes them: Rooms opens again with every strip closed', async () => {
    render()
    await open('Patio')
    unmount(component)
    expect(controls.open).toBe(null)
    component = mount(Rooms, { target, props: { live } })
    flushSync()
    expect(expanded('Patio')).toBe(false)
    expect(panel('Patio')).toBeNull()
  })
})

describe('the room picker', () => {
  test('a group: a key per room in its strip order, the first pressed and read', async () => {
    render()
    await open('Living Room')
    expect(picker('Living Room').map(text)).toEqual(['Living Room', 'Den', 'Kitchen'])
    expect(picked('Living Room')).toEqual(['Living Room'])
    expect(api.getRoomSettings).toHaveBeenCalledWith('LR')
    expect(api.getRoomSettings).toHaveBeenCalledTimes(1)
  })

  test('a room on its own: no picker', async () => {
    render()
    await open('Patio')
    expect(picker('Patio')).toEqual([])
  })

  test('picking a room reads its settings, and the knobs and switches go to it', async () => {
    speakers.DEN.bass = -4
    render()
    await open('Living Room')
    await choose('Living Room', 'Den')
    expect(picked('Living Room')).toEqual(['Den'])
    expect(api.getRoomSettings).toHaveBeenLastCalledWith('DEN')
    expect(valueOf(control('Bass'))).toBe('-4')
    slide(control('Treble'), 3)
    click(control('Loudness'))
    await settle()
    expect(sent()).toEqual([
      ['DEN', { treble: 3 }],
      ['DEN', { loudness: false }],
    ])
    expect(display.value).toMatchObject({ label: 'DEN · TREBLE', text: '+3' })
  })

  test('the room adjusted leaving the group: back to the first room', async () => {
    render()
    await open('Living Room')
    await choose('Living Room', 'Den')
    live.set(withoutDen())
    await settle()
    expect(picker('Living Room').map(text)).toEqual(['Living Room', 'Kitchen'])
    expect(picked('Living Room')).toEqual(['Living Room'])
    expect(api.getRoomSettings).toHaveBeenLastCalledWith('LR')
  })

  test('the room adjusted renamed: its key shows the new name', async () => {
    render()
    await open('Living Room')
    await choose('Living Room', 'Kitchen')
    live.set(home({ rooms: { KIT: { name: 'Galley' } } }))
    await settle()
    expect(picked('Living Room')).toEqual(['Galley'])
    slide(control('Bass'), 2)
    expect(display.value).toMatchObject({ label: 'GALLEY · BASS' })
    expect(api.getRoomSettings).toHaveBeenCalledTimes(2) // no read again: the same room
  })
})

describe('opening', () => {
  test("reads the room's settings from its speaker, Loading… until then", async () => {
    const reply = deferred()
    api.getRoomSettings.mockReturnValue(reply.promise)
    render()
    click(controlsKey('Patio'))
    flushSync()
    expect(text(panel('Patio'))).toContain('Loading…')
    expect(api.getRoomSettings).toHaveBeenCalledWith('PAT')

    reply.resolve({ ...FLAT, bass: -3, treble: 4, balance: -40, loudness: false, line_in: null })
    await settle()
    expect(text(panel('Patio'))).not.toContain('Loading…')
    expect(valueOf(control('Bass'))).toBe('-3')
    expect(valueOf(control('Treble'))).toBe('4')
    expect(valueOf(control('Balance'))).toBe('-40')
    expect(on(control('Loudness'))).toBe(false)
    expect(on(control('Status light'))).toBe(true)
    expect(on(control('Lock touch controls'))).toBe(false)
  })

  test('knobs and their caps, LOUDNESS, LIGHT and LOCK', async () => {
    render()
    await open('Patio')
    const knobs = [...panel('Patio').querySelectorAll('[role="slider"]')].filter(
      (k) => k.tagName === 'DIV',
    )
    expect(knobs.map(nameOf)).toEqual(['Bass', 'Treble', 'Balance'])
    const caps = knobs.map((k) => ['blue', 'green'].find((c) => k.querySelector(`.cap.${c}`)))
    expect(caps).toEqual(['blue', 'green', undefined]) // balance's is grey
    const switches = [...panel('Patio').querySelectorAll('[role="switch"]')]
    expect(switches.map((s) => text(s.querySelector('.name')))).toEqual([
      'Loudness',
      'Light',
      'Lock',
    ])
    expect(switches.map(nameOf)).toEqual(['Loudness', 'Status light', 'Lock touch controls'])
  })

  test('the room adjusted is named in the panel, as the live state has it', async () => {
    render()
    await open('Patio')
    expect(text(panel('Patio').querySelector('.room'))).toBe('Patio')
    live.set(home({ rooms: { PAT: { name: 'Garden' } } }))
    flushSync()
    expect(text(panel('Garden').querySelector('.room'))).toBe('Garden')
  })

  test('knobs show their value, balance as a side (L 40, C, R 40)', async () => {
    speakers.PAT = { ...speakers.PAT, bass: 3, treble: -2, balance: -40 }
    render()
    await open('Patio')
    const readout = (name) => text(control(name).querySelector('.readout'))
    expect([readout('Bass'), readout('Treble'), readout('Balance')]).toEqual(['+3', '−2', 'L 40'])
    expect(control('Balance').getAttribute('aria-valuetext')).toBe('40 to the left')
    const range = (name) =>
      ['aria-valuemin', 'aria-valuemax'].map((a) => control(name).getAttribute(a))
    expect(range('Bass')).toEqual(['-10', '10'])
    expect(range('Treble')).toEqual(['-10', '10'])
    expect(range('Balance')).toEqual(['-100', '100'])
    slide(control('Balance'), 0)
    expect(readout('Balance')).toBe('C')
    slide(control('Balance'), 25)
    expect(readout('Balance')).toBe('R 25')
  })

  test('a speaker without a line-in has no Line-in section', async () => {
    render()
    await open('Living Room')
    await choose('Living Room', 'Den')
    expect(control('Bass')).not.toBeNull()
    expect(heading('Line-in')).toBeNull()
    expect(control('Source level')).toBeNull()
  })

  test("one with a line-in shows its settings; autoplay's own once AUTOPLAY opens", async () => {
    render()
    await open('Patio')
    expect(heading('Line-in')).not.toBeNull()
    expect(control('Name').value).toBe('Audio Component')
    expect(control('Source level').value).toBe('4')
    expect(text(control('Source level').closest('.setting').querySelector('.value'))).toBe('4')
    const key = button('Autoplay')
    expect(key.getAttribute('aria-expanded')).toBe('false')
    expect(ledLit(key)).toBe(false) // autoplay is off
    expect(control('Autoplay room')).toBeNull()
    click(key)
    expect(key.getAttribute('aria-expanded')).toBe('true')
    const autoplay = control('Autoplay room')
    expect(autoplay.value).toBe('')
    expect([...autoplay.options].map((o) => o.textContent)).toEqual([
      'Off',
      'Den',
      'Kitchen',
      'Living Room',
      'Patio',
    ])
    expect(control('Include grouped rooms')).toBeNull()
    expect(control('Set the volume')).toBeNull()
  })

  test("no AUTOPLAY key, nor its rows, while the hub doesn't offer autoplay", async () => {
    speakers.PAT.line_in = { ...LINE_IN, ...UNREAD }
    render()
    await open('Patio')
    expect(control('Source level').value).toBe('4')
    expect(button('Autoplay')).toBeUndefined()
    expect(control('Autoplay room')).toBeNull()
    expect(control('Include grouped rooms')).toBeNull()
    expect(control('Set the volume')).toBeNull()
  })

  test("autoplay's room, volume and grouped rooms as the speaker has them", async () => {
    speakers.PAT.line_in = {
      ...LINE_IN,
      autoplay_room_uuid: 'LR',
      autoplay_volume: 35,
      autoplay_include_linked: true,
    }
    render()
    await open('Patio')
    expect(ledLit(button('Autoplay'))).toBe(true)
    click(button('Autoplay'))
    expect(control('Autoplay room').value).toBe('LR')
    expect(on(control('Include grouped rooms'))).toBe(true)
    expect(on(control('Set the volume'))).toBe(true)
    expect(control('Autoplay volume').value).toBe('35')
  })

  test('an autoplay room the hub no longer knows is shown as such', async () => {
    speakers.PAT.line_in = { ...LINE_IN, autoplay_room_uuid: 'RINCON_GONE' }
    render()
    await open('Patio')
    click(button('Autoplay'))
    const autoplay = control('Autoplay room')
    expect(autoplay.value).toBe('RINCON_GONE')
    expect(autoplay.selectedOptions[0].textContent).toBe('A room not found')
  })

  test('a read that fails says why, and Try again reads again', async () => {
    api.getRoomSettings.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await open('Patio')
    expect(text(panel('Patio'))).toContain("Patio isn't responding")
    expect(control('Bass')).toBeNull()
    click(button('Try again'))
    await settle()
    expect(valueOf(control('Bass'))).toBe('0')
  })

  test('a reply for a room the panel has moved on from is not shown', async () => {
    const late = deferred()
    api.getRoomSettings.mockReturnValueOnce(late.promise)
    render()
    await open('Living Room') // reading Living Room's, slowly
    await choose('Living Room', 'Den')
    late.resolve({ ...FLAT, bass: 9, line_in: { ...LINE_IN } })
    await settle()
    expect(picked('Living Room')).toEqual(['Den'])
    expect(valueOf(control('Bass'))).toBe('0')
    expect(heading('Line-in')).toBeNull()
  })

  test('a reply for a panel closed and opened again is not shown', async () => {
    const late = deferred()
    api.getRoomSettings.mockReturnValueOnce(late.promise)
    render()
    await open('Patio')
    await close('Patio')
    await open('Patio')
    late.resolve({ ...FLAT, bass: 9, line_in: null })
    await settle()
    expect(valueOf(control('Bass'))).toBe('0')
    expect(heading('Line-in')).not.toBeNull()
  })
})

describe('changing them', () => {
  test('turning a knob sends at once, then the latest every 150 ms (trailing)', async () => {
    render()
    await open('Patio')
    vi.useFakeTimers()
    const bass = control('Bass')
    grab(bass)
    turn(3)
    expect(sent()).toEqual([['PAT', { bass: 3 }]])
    turn(4)
    turn(5)
    await vi.advanceTimersByTimeAsync(149)
    expect(sent()).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(sent()).toEqual([
      ['PAT', { bass: 3 }],
      ['PAT', { bass: 5 }],
    ])
    letGo()
    await vi.advanceTimersByTimeAsync(300)
    expect(valueOf(bass)).toBe('5')
    expect(text(bass.querySelector('.readout'))).toBe('+5')
  })

  test('the display shows the value as it turns: "<ROOM> · BASS", for 1.5 s', async () => {
    render()
    await open('Patio')
    vi.useFakeTimers()
    grab(control('Bass'))
    turn(-2)
    expect(display.value).toEqual({
      label: 'PATIO · BASS',
      value: -2,
      min: -10,
      max: 10,
      text: '−2',
    })
    letGo()
    slide(control('Balance'), -40)
    expect(display.value).toEqual({
      label: 'PATIO · BALANCE',
      value: -40,
      min: -100,
      max: 100,
      text: 'L 40',
    })
    slide(control('Treble'), 2)
    expect(display.value).toMatchObject({ label: 'PATIO · TREBLE', text: '+2' })
    slide(control('Source level'), 7)
    expect(display.value).toMatchObject({ label: 'PATIO · LINE IN', value: 7, text: '7' })
    await vi.advanceTimersByTimeAsync(1500)
    expect(display.value).toBe(null)
  })

  test('a knob turned from the keyboard sends too', async () => {
    render()
    await open('Patio')
    vi.useFakeTimers()
    const treble = control('Treble')
    treble.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }))
    flushSync()
    expect(sent()).toEqual([['PAT', { treble: 1 }]])
    press(treble, 'ArrowUp')
    expect(valueOf(treble)).toBe('2')
    await vi.advanceTimersByTimeAsync(150)
    expect(sent().at(-1)).toEqual(['PAT', { treble: 2 }])
  })

  test('treble, balance and the source level send their own setting', async () => {
    render()
    await open('Patio')
    slide(control('Treble'), -6)
    slide(control('Balance'), 30)
    slide(control('Source level'), 9)
    await settle()
    expect(sent()).toEqual([
      ['PAT', { treble: -6 }],
      ['PAT', { balance: 30 }],
      ['PAT', { line_in: { level: 9 } }],
    ])
  })

  test('turned near the centre, balance stops there; arrow keys step past it', async () => {
    render()
    await open('Patio')
    vi.useFakeTimers()
    const balance = control('Balance')
    grab(balance)
    turn(4)
    expect(valueOf(balance)).toBe('0')
    turn(-5)
    expect(valueOf(balance)).toBe('0')
    turn(6)
    expect(valueOf(balance)).toBe('6')
    letGo()
    await vi.advanceTimersByTimeAsync(150)
    for (let i = 0; i < 5; i += 1) press(balance, 'ArrowDown') // keys, not a drag
    expect(valueOf(balance)).toBe('1')
    await vi.advanceTimersByTimeAsync(150)
    expect(sent().map(([, changes]) => changes.balance)).toEqual([0, 6, 1])
  })

  test('a press whose pointerup is lost leaves no detent: keys step past the centre', async () => {
    render()
    await open('Patio')
    const balance = control('Balance')
    const down = { clientY: 100, pointerId: 1, bubbles: true }
    balance.dispatchEvent(new PointerEvent('pointerdown', down))
    flushSync() // its pointerup never comes here (lost)
    press(balance, 'ArrowUp')
    expect(valueOf(balance)).toBe('1')
    press(balance, 'ArrowUp')
    expect(valueOf(balance)).toBe('2')
  })

  test('a turn that ends on blur (no pointerup) leaves no detent behind either', async () => {
    render()
    await open('Patio')
    const balance = control('Balance')
    grab(balance)
    turn(6)
    balance.dispatchEvent(new FocusEvent('blur'))
    flushSync()
    held = null
    balance.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    flushSync()
    expect(valueOf(balance)).toBe('5')
  })

  test('RESET sets bass, treble and balance to flat in one request', async () => {
    speakers.PAT = { ...speakers.PAT, bass: 3, treble: -2, balance: 20 }
    render()
    await open('Patio')
    click(button('Reset'))
    await settle()
    expect(sent()).toEqual([['PAT', { bass: 0, treble: 0, balance: 0 }]])
    expect(['Bass', 'Treble', 'Balance'].map((name) => valueOf(control(name)))).toEqual([
      '0',
      '0',
      '0',
    ])
  })

  test.each([
    ['Loudness', { loudness: false }],
    ['Status light', { status_light: false }],
    ['Lock touch controls', { buttons_locked: true }],
  ])('%s sends at once, and waits for its answer', async (label, changes) => {
    const reply = deferred()
    api.updateRoomSettings.mockReturnValue(reply.promise)
    render()
    await open('Patio')
    const box = control(label)
    expect(box.getAttribute('role')).toBe('switch')
    click(box)
    expect(sent()).toEqual([['PAT', changes]])
    expect(box.disabled).toBe(true)
    reply.resolve(null)
    await settle()
    expect(box.disabled).toBe(false)
    expect(on(box)).toBe(Object.values(changes)[0])
  })

  test('a change that fails says why in the panel, and the speaker is read again', async () => {
    api.updateRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await open('Patio')
    click(control('Loudness'))
    await settle()
    expect(alert()).toBe("Patio isn't responding")
    expect(api.getRoomSettings).toHaveBeenCalledTimes(2)
    expect(on(control('Loudness'))).toBe(true) // as the speaker has it, the lever back up
    expect(appToast.text).toBe('') // said once, by the panel

    api.updateRoomSettings.mockResolvedValue(null)
    click(control('Status light'))
    await settle()
    expect(alert()).toBe('') // the next change clears it
  })

  test('if it then cannot be read either, its values are not shown, only why', async () => {
    api.updateRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await open('Patio')
    api.getRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    click(control('Loudness'))
    await settle()
    expect(control('Loudness')).toBeNull() // not the value it was asked to take
    expect(text(panel('Patio'))).toContain("Patio isn't responding. Try again")
    expect(alert()).toBe('') // said once
    api.getRoomSettings.mockImplementation(async (uuid) => structuredClone(speakers[uuid]))
    click(button('Try again'))
    await settle()
    expect(on(control('Loudness'))).toBe(true)
  })

  test('a setting the speaker refuses (409) says so', async () => {
    api.updateRoomSettings.mockRejectedValue(new ApiError(409, 'not_supported'))
    render()
    await open('Patio')
    click(control('Lock touch controls'))
    await settle()
    expect(alert()).toBe("Patio didn't accept that setting")
  })

  test('a change that fails after the panel has closed is a message on the display', async () => {
    const reply = deferred()
    api.updateRoomSettings.mockReturnValue(reply.promise)
    render()
    await open('Patio')
    click(control('Loudness'))
    await close('Patio')
    reply.reject(new ApiError(503, 'unreachable', 'Patio'))
    await settle()
    expect(appToast.text).toBe("Patio isn't responding")
  })

  test('a change that fails after another room was picked is a message on the display', async () => {
    const reply = deferred()
    api.updateRoomSettings.mockReturnValue(reply.promise)
    render()
    await open('Living Room')
    click(control('Loudness'))
    await choose('Living Room', 'Den')
    reply.reject(new ApiError(503, 'unreachable', 'Living Room'))
    await settle()
    expect(appToast.text).toBe("Living Room isn't responding")
    expect(alert()).toBe('')
  })

  test('a value waiting when the panel reopens on its room, unread yet, still goes', async () => {
    const first = deferred()
    api.updateRoomSettings.mockReturnValueOnce(first.promise)
    render()
    await open('Patio')
    grab(control('Bass'))
    turn(2) // sent; slow to answer
    turn(6) // waits for it
    letGo()
    await close('Patio')
    const reading = deferred()
    api.getRoomSettings.mockReturnValueOnce(reading.promise)
    click(controlsKey('Patio')) // its settings not read yet
    await settle()
    first.resolve(null)
    await settle()
    expect(sent()).toEqual([
      ['PAT', { bass: 2 }],
      ['PAT', { bass: 6 }],
    ])
    reading.resolve({ ...speakers.PAT, bass: 6 })
    await settle()
    expect(valueOf(control('Bass'))).toBe('6')
  })

  test('a value still waiting when another room is picked goes to its own', async () => {
    const first = deferred()
    api.updateRoomSettings.mockReturnValueOnce(first.promise)
    render()
    await open('Living Room')
    grab(control('Bass'))
    turn(2) // sent; slow to answer
    turn(6) // waits for it
    letGo()
    await choose('Living Room', 'Den')
    first.resolve(null)
    await settle()
    expect(sent()).toEqual([
      ['LR', { bass: 2 }],
      ['LR', { bass: 6 }],
    ])
  })

  test('a value still waiting when another strip opens goes to its own', async () => {
    const first = deferred()
    api.updateRoomSettings.mockReturnValueOnce(first.promise)
    render()
    await open('Patio')
    vi.useFakeTimers()
    grab(control('Bass'))
    turn(2)
    turn(6)
    letGo()
    click(controlsKey('Living Room')) // Patio's slide closed: its knob still there for 200 ms
    first.resolve(null)
    await vi.advanceTimersByTimeAsync(150) // the throttle's interval
    expect(sent()).toEqual([
      ['PAT', { bass: 2 }],
      ['PAT', { bass: 6 }],
    ])
  })
})

describe('the line-in', () => {
  test('Save sends the name trimmed; an empty one is refused here', async () => {
    render()
    await open('Patio')
    const name = control('Name')
    type(name, '   ')
    click(button('Save'))
    await settle()
    expect(sent()).toEqual([])
    expect(name.getAttribute('aria-invalid')).toBe('true')
    const problem = target.querySelector(`#${name.getAttribute('aria-describedby')}`)
    expect(text(problem)).toBe('Enter a name of 1 to 30 characters')
    expect(document.activeElement).toBe(name)

    type(name, '  Record Player ')
    expect(name.getAttribute('aria-invalid')).toBe('false')
    click(button('Save'))
    await settle()
    expect(sent()).toEqual([['PAT', { line_in: { name: 'Record Player' } }]])
    expect(text(panel('Patio').querySelector('[role="status"]'))).toBe('Saved')
    expect(name.maxLength).toBe(30)
  })

  test('a name saved as the panel reopens on its room, unread yet, is no error', async () => {
    const saving = deferred()
    api.updateRoomSettings.mockReturnValueOnce(saving.promise)
    render()
    await open('Patio')
    type(control('Name'), 'Record Player')
    click(button('Save'))
    await close('Patio')
    const reading = deferred()
    api.getRoomSettings.mockReturnValueOnce(reading.promise)
    click(controlsKey('Patio')) // its settings not read yet
    await settle()
    saving.resolve(null)
    await settle()
    expect(alert()).toBe('')
    expect(appToast.text).toBe('')
    reading.resolve({ ...speakers.PAT, line_in: { ...LINE_IN, name: 'Record Player' } })
    await settle()
    expect(control('Name').value).toBe('Record Player')
    expect(alert()).toBe('')
    expect(api.getRoomSettings).toHaveBeenCalledTimes(2) // on each opening, and only then
  })

  test('a name the hub refuses (422) is flagged on the field', async () => {
    api.updateRoomSettings.mockRejectedValue(
      new ApiError(422, 'http_error', null, [
        { type: 'control_characters', loc: ['body', 'line_in', 'name'] },
      ]),
    )
    render()
    await open('Patio')
    type(control('Name'), 'Record\tPlayer')
    click(button('Save'))
    await settle()
    expect(control('Name').getAttribute('aria-invalid')).toBe('true')
    expect(text(panel('Patio'))).toContain("Names can't contain tabs or other control characters")
  })

  test('autoplay: a room sends its uuid, Off sends null; the LED follows', async () => {
    render()
    await open('Patio')
    click(button('Autoplay'))
    pick(control('Autoplay room'), 'LR')
    await settle()
    expect(ledLit(button('Autoplay'))).toBe(true)
    expect(on(control('Include grouped rooms'))).toBe(false)
    pick(control('Autoplay room'), '')
    await settle()
    expect(sent()).toEqual([
      ['PAT', { line_in: { autoplay_room_uuid: 'LR' } }],
      ['PAT', { line_in: { autoplay_room_uuid: null } }],
    ])
    expect(control('Include grouped rooms')).toBeNull()
  })

  test("autoplay volume: on starts from the speaker's own, off sends null", async () => {
    speakers.PAT.line_in = { ...LINE_IN, autoplay_room_uuid: 'LR' }
    render()
    await open('Patio')
    click(button('Autoplay'))
    click(control('Set the volume'))
    await settle()
    expect(control('Autoplay volume').value).toBe('40')
    slide(control('Autoplay volume'), 30)
    click(control('Include grouped rooms'))
    await settle()
    click(control('Set the volume'))
    await settle()
    expect(sent()).toEqual([
      ['PAT', { line_in: { autoplay_volume: 40 } }],
      ['PAT', { line_in: { autoplay_volume: 30 } }],
      ['PAT', { line_in: { autoplay_include_linked: true } }],
      ['PAT', { line_in: { autoplay_volume: null } }],
    ])
    expect(control('Autoplay volume')).toBeNull()
  })
})
