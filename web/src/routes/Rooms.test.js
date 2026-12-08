import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, group, home, track } from '../../test/home.js'
import { reactive } from '../../test/reactive.svelte.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { focus } from '../lib/focus.svelte.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import Rooms from './Rooms.svelte'

vi.mock('../lib/api.js', async (importOriginal) => {
  const real = await importOriginal()
  const stub = () => vi.fn(async () => null)
  return {
    ...real,
    play: stub(),
    pause: stub(),
    next: stub(),
    previous: stub(),
    setGroupVolume: stub(),
    setPlayMode: stub(),
    setCrossfade: stub(),
    setSleepTimer: stub(),
    setRoomVolume: stub(),
    setMute: stub(),
    join: stub(),
    unjoin: stub(),
    party: stub(),
  }
})

let target
let component
let live
let view // the props App passes besides live: `shown`, the group the display shows

function render(state, shown = null) {
  live = fakeLive(state)
  view = reactive({ shown })
  component = mount(Rooms, {
    target,
    props: {
      live,
      get shown() {
        return view.shown
      },
    },
  })
  flushSync()
}

const cards = () => [...target.querySelectorAll('article')]
const heading = (strip) => strip.querySelector('h2').textContent
/** The strip of the group `name` leads: its tape reads "CH <n> · <name>[ · <others>]". */
const card = (name) =>
  cards().find((a) => new RegExp(`^CH \\d+ · ${name}( · |$)`).test(heading(a)))
/** The group sheet ("Group…") of the group `name` leads. */
const sheet = (name) =>
  [...target.querySelectorAll('dialog')].find(
    (d) => d.querySelector('h2').textContent === `Group with ${name}`,
  )
const labelled = (root, label) => root.querySelector(`[aria-label="${label}"]`)
const withText = (root, selector, text) =>
  [...root.querySelectorAll(selector)].find((e) => e.textContent.trim() === text)
const toast = () => appToast.text // App.svelte shows it
const lit = (led) => led.classList.contains('on')
/** A key's LED. */
const ledOf = (key) => key.querySelector('.led')

function click(element) {
  element.click()
  flushSync()
}

function slide(slider, value) {
  slider.value = String(value)
  slider.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

/** Open the group sheet of the group `name` leads, from its strip's Group… key. */
function openSheet(name) {
  click(withText(card(name), 'button', 'Group…'))
  return sheet(name)
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  vi.clearAllMocks()
  appToast.clear()
  focus.reset()
  // jsdom has no showModal(): open and close as a browser does, with its close event.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    if (!this.open) return
    this.open = false
    this.dispatchEvent(new Event('close'))
  }
})

afterEach(() => {
  unmount(component)
  target.remove()
  focus.reset()
  delete HTMLDialogElement.prototype.showModal
  delete HTMLDialogElement.prototype.close
  vi.useRealTimers()
})

describe('cards', () => {
  test('one card per group, ordered by coordinator name, its rooms in the title', () => {
    render(home())
    expect(cards().map(heading)).toEqual(['CH 1 · Living Room · Den · Kitchen', 'CH 2 · Patio'])
  })

  test('the strip label: CH, its 1-based place on Rooms, then its rooms, the leader first', () => {
    const state = home()
    state.groups = [group('KIT', ['KIT', 'DEN']), group('LR', ['LR']), group('PAT', ['PAT'])]
    render(state)
    const tape = cards()[0].querySelector('.tape')
    expect(tape.textContent).toBe('CH 1 · Kitchen · Den')
    expect(tape.classList.contains('wrap')).toBe(true) // read whole: a long one wraps, not cut
    expect(cards().map(heading)).toEqual(['CH 1 · Kitchen · Den', 'CH 2 · Living Room', 'CH 3 · Patio'])
  })

  test('nothing playing: a placeholder instead of the art, and Play', () => {
    render(home())
    const patio = card('Patio')
    expect(patio.textContent).toContain('Nothing playing')
    expect(patio.querySelector('img')).toBeNull()
    expect(labelled(patio, 'Play')).not.toBeNull()
  })

  test('a playing track: its art, title, artist and album, and Pause', () => {
    render(
      home({
        patio: {
          transport: 'PLAYING',
          track: track({ title: 'T', artist: 'A', album: 'B', art_url: 'http://x/art.jpg' }),
        },
      }),
    )
    const patio = card('Patio')
    expect(patio.querySelector('img').getAttribute('src')).toBe('http://x/art.jpg')
    expect(patio.textContent).toContain('T')
    expect(patio.textContent).toContain('A — B')
    expect(labelled(patio, 'Pause')).not.toBeNull()
    expect(labelled(patio, 'Play')).toBeNull()
  })

  test('art that fails to load falls back to the placeholder', () => {
    render(home({ patio: { track: track({ title: 'T', art_url: 'http://x/gone.jpg' }) } }))
    card('Patio').querySelector('img').dispatchEvent(new Event('error'))
    flushSync()
    expect(card('Patio').querySelector('img')).toBeNull()
  })

  test('a station: its name first, and previous and next are off', () => {
    render(home({ patio: { track: track({ station: 'Example FM', title: 'Song' }) } }))
    const patio = card('Patio')
    expect(patio.textContent).toContain('Example FM')
    expect(labelled(patio, 'Previous track').disabled).toBe(true)
    expect(labelled(patio, 'Next track').disabled).toBe(true)
    expect(labelled(card('Living Room'), 'Next track').disabled).toBe(false)
  })

  test('Music and Queue link to the group pages', () => {
    render(home())
    const patio = card('Patio')
    expect(withText(patio, 'a', 'Music').getAttribute('href')).toBe('#/pick/PAT')
    expect(withText(patio, 'a', 'Queue').getAttribute('href')).toBe('#/queue/PAT')
  })

  test('no state yet, and no speakers at all', () => {
    render(null)
    expect(cards()).toEqual([])
    expect(target.textContent).toContain('Connecting')
    live.set({ rooms: {}, groups: [] })
    flushSync()
    expect(target.textContent).toContain('Discover')
  })
})

describe('offline', () => {
  test("an offline coordinator: the group's controls are off, its other rooms still work", () => {
    render(home({ rooms: { LR: { online: false } } }))
    const living = card('Living Room')
    expect(living.textContent).toContain("Living Room isn't responding")
    expect(living.classList.contains('offline')).toBe(false) // offline is per room
    for (const label of ['Play', 'Previous track', 'Next track']) {
      expect(labelled(living, label).disabled).toBe(true)
    }
    expect(labelled(living, 'Group volume, Living Room + Den + Kitchen').disabled).toBe(true)
    expect(withText(living, 'button', 'Music').disabled).toBe(true) // they act on the coordinator
    expect(withText(living, 'button', 'Queue').disabled).toBe(true)
    expect(withText(living, 'button', 'Group…').disabled).toBe(false)
    expect(withText(living, 'button', 'Mute').disabled).toBe(false) // it goes to each room

    const rooms = openSheet('Living Room')
    expect(labelled(rooms, 'Living Room volume').disabled).toBe(true)
    expect(labelled(rooms, 'Den volume').disabled).toBe(false)
    click(labelled(rooms, 'Mute Den'))
    expect(api.setMute).toHaveBeenCalledWith('DEN', true)
  })

  test('a room no group lists is greyed, says Offline, and has no controls', () => {
    const state = home({ rooms: { PAT: { online: false } } })
    state.groups = state.groups.filter((g) => g.coordinator_uuid !== 'PAT')
    render(state)
    expect(cards().length).toBe(2)
    const patio = card('Patio')
    expect(patio.classList.contains('offline')).toBe(true)
    expect(patio.textContent).toContain('Offline')
    expect(patio.querySelector('button')).toBeNull()
    expect(patio.querySelector('input')).toBeNull()
    expect(card('Living Room').classList.contains('offline')).toBe(false)
  })

  test("an offline member is marked in its group's sheet, its controls off", () => {
    render(home({ rooms: { KIT: { online: false } } }))
    const rooms = openSheet('Living Room')
    const kitchen = [...rooms.querySelectorAll('li')].find((li) => li.textContent.includes('Kitchen'))
    expect(kitchen.textContent).toContain('Offline')
    expect(kitchen.classList.contains('offline')).toBe(true)
    expect(labelled(rooms, 'Kitchen volume').disabled).toBe(true)
    expect(labelled(rooms, 'Mute Kitchen').disabled).toBe(true)
    expect(labelled(rooms, 'Den volume').disabled).toBe(false)
  })
})

describe('the channel strip', () => {
  const ladderLit = (strip) => strip.querySelectorAll('.seg.on').length
  /** The strip's select LED: green, lit while the display shows its group. */
  const select = (strip) => strip.querySelector('.sel .led')

  test('the LED ladder shows the group volume setting, and follows the fader', () => {
    render(home({ patio: { group_volume: 50 } }))
    expect(ladderLit(card('Patio'))).toBe(6) // of 12
    live.set(home({ patio: { group_volume: 100 } }))
    flushSync()
    expect(ladderLit(card('Patio'))).toBe(12)
    slide(labelled(card('Patio'), 'Group volume, Patio'), 25)
    expect(ladderLit(card('Patio'))).toBe(3) // under the finger, before the hub says a thing
  })

  test('a tap anywhere on a strip selects it: its group goes on the display', () => {
    render(home())
    const patio = card('Patio')
    click(patio.querySelector('.now')) // its art and what it plays: no control there
    expect(focus.touched.coord).toBe('PAT')
    click(card('Living Room').querySelector('h2')) // its tape
    expect(focus.touched.coord).toBe('LR')
    click(card('Patio').querySelector('.face')) // the plate itself
    expect(focus.touched.coord).toBe('PAT')
  })

  test('opening CONTROLS selects its strip too (its requests go to rooms, not the group)', () => {
    render(home())
    click(labelled(card('Living Room'), 'Room controls for Living Room + Den + Kitchen'))
    expect(focus.touched.coord).toBe('LR')
  })

  test('SEL is a key: it selects the strip, pressed while the display shows its group', () => {
    render(home(), 'LR')
    const titles = { Patio: 'Patio', 'Living Room': 'Living Room + Den + Kitchen' }
    const sel = (name) => labelled(card(name), `Select ${titles[name]}`)
    expect(sel('Patio').tagName).toBe('BUTTON')
    expect(sel('Patio').getAttribute('aria-pressed')).toBe('false')
    expect(sel('Living Room').getAttribute('aria-pressed')).toBe('true')
    click(sel('Patio'))
    expect(focus.touched.coord).toBe('PAT')
    view.shown = 'PAT' // App's shownFocus follows the touch
    flushSync()
    expect(sel('Patio').getAttribute('aria-pressed')).toBe('true')
    expect(sel('Living Room').getAttribute('aria-pressed')).toBe('false')
  })

  test('a room no group lists selects nothing when tapped', () => {
    const state = home({ rooms: { PAT: { online: false } } })
    state.groups = state.groups.filter((g) => g.coordinator_uuid !== 'PAT')
    render(state)
    click(card('Patio').querySelector('.face'))
    expect(focus.touched).toBeNull()
  })

  test("the select LED is lit on the group the display shows, and says so", () => {
    render(home(), 'PAT')
    expect(select(card('Patio')).classList.contains('green')).toBe(true)
    expect(lit(select(card('Patio')))).toBe(true)
    expect(lit(select(card('Living Room')))).toBe(false)
    expect(card('Patio').textContent).toContain('On the display')
    expect(card('Living Room').textContent).not.toContain('On the display')

    view.shown = 'LR'
    flushSync()
    expect(lit(select(card('Patio')))).toBe(false)
    expect(lit(select(card('Living Room')))).toBe(true)

    view.shown = null // nothing shown: the idle screens
    flushSync()
    expect(cards().map((strip) => lit(select(strip)))).toEqual([false, false])
  })

  test('the transport keys have LEDs: play lit while playing, mute while muted', () => {
    render(home({ living: { transport: 'PLAYING' } }))
    expect(lit(ledOf(labelled(card('Living Room'), 'Pause')))).toBe(true)
    expect(ledOf(labelled(card('Living Room'), 'Pause')).classList.contains('green')).toBe(true)
    expect(lit(ledOf(labelled(card('Patio'), 'Play')))).toBe(false)
    const mute = withText(card('Patio'), 'button', 'Mute')
    expect(mute.getAttribute('aria-pressed')).toBe('false')
    expect(lit(ledOf(mute))).toBe(false)
    live.set(home({ rooms: { PAT: { muted: true } } }))
    flushSync()
    expect(lit(ledOf(withText(card('Patio'), 'button', 'Mute')))).toBe(true)
  })

  test("MUTE mutes every room of the group that answers; lit only when they all are", () => {
    render(home({ rooms: { DEN: { muted: true }, KIT: { online: false } } }))
    const mute = () => withText(card('Living Room'), 'button', 'Mute')
    expect(mute().getAttribute('aria-pressed')).toBe('false') // Living Room isn't muted
    click(mute())
    expect(api.setMute.mock.calls).toEqual([
      ['LR', true],
      ['DEN', true],
    ]) // not Kitchen: offline
    expect(mute().getAttribute('aria-pressed')).toBe('true') // at once

    vi.clearAllMocks()
    live.set(home({ rooms: { LR: { muted: true }, DEN: { muted: true }, KIT: { online: false } } }))
    flushSync()
    click(mute())
    expect(api.setMute.mock.calls).toEqual([
      ['LR', false],
      ['DEN', false],
    ])
  })

  test('a MUTE that fails goes back to the state and says why', async () => {
    const request = deferred()
    api.setMute.mockReturnValueOnce(request.promise)
    render(home())
    const mute = () => withText(card('Patio'), 'button', 'Mute')
    click(mute())
    expect(mute().getAttribute('aria-pressed')).toBe('true')
    request.reject(new ApiError(503, 'unreachable', 'Patio'))
    await new Promise((resolve) => setTimeout(resolve, 0))
    flushSync()
    expect(mute().getAttribute('aria-pressed')).toBe('false')
    expect(toast()).toBe("Patio isn't responding")
  })

  test('a MUTE one room refuses shows until every room has answered; the first refusal is said', async () => {
    const answers = [deferred(), deferred(), deferred()]
    for (const answer of answers) api.setMute.mockReturnValueOnce(answer.promise)
    render(home())
    const mute = () => withText(card('Living Room'), 'button', 'Mute')
    const settled = async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
      flushSync()
    }
    click(mute())
    expect(api.setMute.mock.calls.map(([uuid]) => uuid)).toEqual(['LR', 'DEN', 'KIT'])
    answers[1].reject(new ApiError(503, 'unreachable', 'Den'))
    await settled()
    expect(mute().getAttribute('aria-pressed')).toBe('true') // the others are on their way
    expect(toast()).toBe('')
    answers[2].reject(new ApiError(503, 'unreachable', 'Kitchen'))
    answers[0].resolve(null)
    await settled()
    expect(mute().getAttribute('aria-pressed')).toBe('false') // the state again
    expect(toast()).toBe("Den isn't responding")
  })

  test('Group… opens its sheet, which puts its group on the display', () => {
    render(home())
    expect(sheet('Patio').open).toBe(false)
    openSheet('Patio')
    expect(sheet('Patio').open).toBe(true)
    expect(focus.touched.coord).toBe('PAT')
  })

  test("the sheet has a fader and MUTE for each of the group's rooms, not for the others", () => {
    render(home())
    const rooms = openSheet('Living Room')
    for (const name of ['Living Room', 'Den', 'Kitchen']) {
      expect(labelled(rooms, `${name} volume`)).not.toBeNull()
      expect(labelled(rooms, `Mute ${name}`)).not.toBeNull()
    }
    expect(labelled(rooms, 'Patio volume')).toBeNull()
    expect(labelled(rooms, 'Mute Patio')).toBeNull()
  })
})

describe('commands', () => {
  test('play, pause, previous and next go to the coordinator', () => {
    render(home({ living: { transport: 'PLAYING' } }))
    click(labelled(card('Patio'), 'Play'))
    click(labelled(card('Living Room'), 'Pause'))
    click(labelled(card('Living Room'), 'Previous track'))
    click(labelled(card('Living Room'), 'Next track'))
    expect(api.play).toHaveBeenCalledWith('PAT')
    expect(api.pause).toHaveBeenCalledWith('LR')
    expect(api.previous).toHaveBeenCalledWith('LR')
    expect(api.next).toHaveBeenCalledWith('LR')
  })

  test('mute sends the opposite of the room state', () => {
    render(home({ rooms: { DEN: { muted: true } } }))
    const rooms = openSheet('Living Room')
    expect(labelled(rooms, 'Mute Den').getAttribute('aria-pressed')).toBe('true')
    click(labelled(rooms, 'Mute Kitchen'))
    click(labelled(rooms, 'Mute Den'))
    expect(api.setMute).toHaveBeenCalledWith('KIT', true)
    expect(api.setMute).toHaveBeenCalledWith('DEN', false)
  })

  test('a room slider sets that room', () => {
    render(home())
    slide(labelled(openSheet('Living Room'), 'Den volume'), 45)
    expect(api.setRoomVolume).toHaveBeenCalledWith('DEN', 45)
  })

  test('a slider gone mid-send still sends its value but reports nothing', async () => {
    let fail
    api.setRoomVolume.mockImplementation(() => new Promise((_, reject) => (fail = reject)))
    render(home())
    const rooms = openSheet('Living Room')
    slide(labelled(rooms, 'Den volume'), 45)
    const state = home()
    state.groups = [group('DEN', ['DEN']), group('LR', ['LR', 'KIT']), group('PAT', ['PAT'])]
    live.set(state) // Den left the group (from the Sonos app): its slider here is destroyed
    flushSync()
    expect(labelled(rooms, 'Den volume')).toBeNull()
    fail(new ApiError(503, 'unreachable', 'Den'))
    await new Promise((resolve) => setTimeout(resolve, 200))
    flushSync()
    expect(api.setRoomVolume).toHaveBeenCalledWith('DEN', 45)
    expect(toast()).toBe('')
    expect(rooms.querySelector('[role=alert]').textContent).toBe('')
  })

  test('All rooms calls party', () => {
    render(home())
    click(withText(target, 'button', 'All rooms'))
    expect(api.party).toHaveBeenCalledOnce()
  })

  test("a speaker that doesn't answer: a toast names it", async () => {
    api.play.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Patio'))
    render(home())
    click(labelled(card('Patio'), 'Play'))
    await vi.waitFor(() => expect(toast()).toBe("Patio isn't responding"))
  })

  test('the hub out of reach: a toast says so', async () => {
    api.party.mockRejectedValueOnce(new ApiError(0, 'network'))
    render(home())
    click(withText(target, 'button', 'All rooms'))
    await vi.waitFor(() => expect(toast()).toBe("Can't reach the hub"))
  })
})

describe('play, pause and mute answer at once', () => {
  /** Let a settled request's handlers run, and the page redraw. */
  async function settled() {
    await new Promise((resolve) => setTimeout(resolve, 0))
    flushSync()
  }

  test('Play shows Pause at once; once it settles, the state wins', async () => {
    const request = deferred()
    api.play.mockReturnValueOnce(request.promise)
    render(home())
    click(labelled(card('Patio'), 'Play'))
    expect(api.play).toHaveBeenCalledWith('PAT')
    expect(labelled(card('Patio'), 'Pause')).not.toBeNull() // before the hub has said a thing

    live.set(home({ patio: { transport: 'PLAYING' } }))
    request.resolve(null)
    await settled()
    expect(labelled(card('Patio'), 'Pause')).not.toBeNull()

    live.set(home({ patio: { transport: 'STOPPED' } })) // stopped from the Sonos app
    flushSync()
    expect(labelled(card('Patio'), 'Play')).not.toBeNull()
  })

  test('Pause shows Play at once', () => {
    api.pause.mockReturnValueOnce(deferred().promise)
    render(home({ living: { transport: 'PLAYING' } }))
    click(labelled(card('Living Room'), 'Pause'))
    expect(api.pause).toHaveBeenCalledWith('LR')
    expect(labelled(card('Living Room'), 'Play')).not.toBeNull()
  })

  test('a play that fails goes back to the state and says why', async () => {
    const request = deferred()
    api.play.mockReturnValueOnce(request.promise)
    render(home())
    click(labelled(card('Patio'), 'Play'))
    request.reject(new ApiError(503, 'unreachable', 'Patio'))
    await settled()
    expect(labelled(card('Patio'), 'Play')).not.toBeNull()
    expect(toast()).toBe("Patio isn't responding")
  })

  test('a second tap while the first is in flight: the last one shows until it settles', async () => {
    const first = deferred()
    const second = deferred()
    api.play.mockReturnValueOnce(first.promise)
    api.pause.mockReturnValueOnce(second.promise)
    render(home())
    click(labelled(card('Patio'), 'Play'))
    click(labelled(card('Patio'), 'Pause'))
    expect(api.pause).toHaveBeenCalledWith('PAT')
    first.resolve(null)
    live.set(home({ patio: { transport: 'PLAYING' } })) // the reading after the first
    await settled()
    expect(labelled(card('Patio'), 'Play')).not.toBeNull() // still the second tap's
    live.set(home({ patio: { transport: 'PAUSED_PLAYBACK' } }))
    second.resolve(null)
    await settled()
    expect(labelled(card('Patio'), 'Play')).not.toBeNull()
  })

  test('mute shows at once, and goes back if it fails, saying why in the sheet', async () => {
    const request = deferred()
    api.setMute.mockReturnValueOnce(request.promise)
    render(home())
    const rooms = openSheet('Living Room')
    click(labelled(rooms, 'Mute Den'))
    expect(api.setMute).toHaveBeenCalledWith('DEN', true)
    expect(labelled(rooms, 'Mute Den').getAttribute('aria-pressed')).toBe('true')
    expect(labelled(rooms, 'Mute Kitchen').getAttribute('aria-pressed')).toBe('false')
    request.reject(new ApiError(503, 'unreachable', 'Den'))
    await settled()
    expect(labelled(rooms, 'Mute Den').getAttribute('aria-pressed')).toBe('false')
    // The modal sheet makes the display under it inert: the sheet says it.
    expect(rooms.querySelector('[role=alert]').textContent).toBe("Den isn't responding")
    expect(toast()).toBe('')
  })

  test('mute that succeeds: the state wins once it settles', async () => {
    const request = deferred()
    api.setMute.mockReturnValueOnce(request.promise)
    render(home())
    const rooms = openSheet('Living Room')
    click(labelled(rooms, 'Mute Den'))
    live.set(home({ rooms: { DEN: { muted: true } } }))
    request.resolve(null)
    await settled()
    expect(labelled(rooms, 'Mute Den').getAttribute('aria-pressed')).toBe('true')
    live.set(home()) // unmuted from the Sonos app
    flushSync()
    expect(labelled(rooms, 'Mute Den').getAttribute('aria-pressed')).toBe('false')
  })
})

describe('group volume slider', () => {
  test('keeps the dragged value until its last send settles, then follows the state', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    let settle
    api.setGroupVolume.mockImplementation(() => new Promise((resolve) => (settle = resolve)))
    render(home())
    const slider = () => labelled(card('Patio'), 'Group volume, Patio')

    slide(slider(), 60)
    expect(api.setGroupVolume).toHaveBeenCalledWith('PAT', 60)
    live.set(home({ patio: { group_volume: 25 } })) // an older reading arrives mid-drag
    flushSync()
    expect(slider().value).toBe('60')

    slider().dispatchEvent(new Event('change', { bubbles: true })) // released
    flushSync()
    expect(slider().value).toBe('60') // its send is still in flight

    live.set(home({ patio: { group_volume: 58 } })) // the hub's reading after the command
    settle()
    await vi.advanceTimersByTimeAsync(150)
    flushSync()
    expect(slider().value).toBe('58') // the state wins

    live.set(home({ patio: { group_volume: 35 } })) // someone else turns it down
    flushSync()
    expect(slider().value).toBe('35')
  })

  test('follows the state when nobody drags it', () => {
    render(home())
    live.set(home({ patio: { group_volume: 42 } }))
    flushSync()
    expect(labelled(card('Patio'), 'Group volume, Patio').value).toBe('42')
  })
})

describe('play modes and the sleep timer', () => {
  const pressed = (root, label) => labelled(root, label).getAttribute('aria-pressed')
  const sleepButton = (root) => root.querySelector('[aria-label^="Sleep timer"]')
  const sleepAfter = (root) => root.querySelector('[role="group"][aria-label="Sleep after"]')

  async function settled() {
    await new Promise((resolve) => setTimeout(resolve, 0))
    flushSync()
  }

  test("show the group's: shuffle, repeat, crossfade and the time left", () => {
    render(
      home({ living: { shuffle: true, repeat: 'one', crossfade: true, sleep_remaining_s: 1500 } }),
    )
    const living = card('Living Room')
    expect(pressed(living, 'Shuffle')).toBe('true')
    expect(labelled(living, 'Repeat one')).not.toBeNull()
    expect(pressed(living, 'Crossfade')).toBe('true')
    expect(sleepButton(living).getAttribute('aria-label')).toBe('Sleep timer, 25 min left')
    expect(sleepButton(living).textContent.trim()).toBe('25 min')

    const patio = card('Patio')
    expect(pressed(patio, 'Shuffle')).toBe('false')
    expect(labelled(patio, 'Repeat off')).not.toBeNull()
    expect(pressed(patio, 'Crossfade')).toBe('false')
    expect(sleepButton(patio).getAttribute('aria-label')).toBe('Sleep timer')
    expect(sleepButton(patio).textContent.trim()).toBe('Sleep')
  })

  test('keys SHUF, RPT, XFADE and SLEEP, each lit when on; RPT green for all, amber for one', () => {
    render(
      home({ living: { shuffle: true, repeat: 'all', crossfade: true, sleep_remaining_s: 600 } }),
    )
    const keys = (root) => [...root.querySelector('.modes').querySelectorAll('button')]
    const living = card('Living Room')
    expect(keys(living).map((key) => key.textContent)).toEqual(['Shuf', 'Rpt', 'Xfade', '10 min'])
    expect(keys(living).map((key) => lit(ledOf(key)))).toEqual([true, true, true, true])
    expect(ledOf(labelled(living, 'Repeat all')).classList.contains('green')).toBe(true)
    expect(ledOf(sleepButton(living)).classList.contains('amber')).toBe(true)
    expect(keys(card('Patio')).map((key) => lit(ledOf(key)))).toEqual([false, false, false, false])

    live.set(home({ living: { repeat: 'one' } }))
    flushSync()
    const one = labelled(card('Living Room'), 'Repeat one')
    expect(one.textContent).toBe('Rpt 1') // not by colour alone
    expect(lit(ledOf(one))).toBe(true)
    expect(ledOf(one).classList.contains('amber')).toBe(true)
  })

  test('shuffle and crossfade toggle; repeat goes off, all, one, off; each keeps the other', async () => {
    const living = () => card('Living Room')
    /** Tap `label`; once its request has settled, the hub's reading is `after`. */
    async function tap(label, after) {
      click(labelled(living(), label))
      await settled()
      live.set(home({ living: after }))
      flushSync()
    }
    render(home({ living: { shuffle: true, repeat: 'all' } }))
    await tap('Shuffle', { shuffle: false, repeat: 'all' })
    expect(api.setPlayMode).toHaveBeenLastCalledWith('LR', false, 'all')
    expect(pressed(living(), 'Shuffle')).toBe('false')
    await tap('Crossfade', { repeat: 'off', crossfade: true })
    expect(api.setCrossfade).toHaveBeenLastCalledWith('LR', true)
    expect(pressed(living(), 'Crossfade')).toBe('true')

    await tap('Repeat off', { repeat: 'all' })
    expect(api.setPlayMode).toHaveBeenLastCalledWith('LR', false, 'all')
    await tap('Repeat all', { shuffle: true, repeat: 'one' })
    expect(api.setPlayMode).toHaveBeenLastCalledWith('LR', false, 'one')
    await tap('Repeat one', { shuffle: true, repeat: 'off' })
    expect(api.setPlayMode).toHaveBeenLastCalledWith('LR', true, 'off')
    expect(labelled(living(), 'Repeat off')).not.toBeNull()
  })

  test('a tap shows at once, and the next tap builds on it while it is in flight', async () => {
    const first = deferred()
    api.setPlayMode.mockReturnValueOnce(first.promise).mockReturnValueOnce(deferred().promise)
    render(home())
    const patio = card('Patio')
    click(labelled(patio, 'Shuffle'))
    expect(pressed(patio, 'Shuffle')).toBe('true') // before the hub has said a thing
    click(labelled(patio, 'Repeat off'))
    expect(api.setPlayMode.mock.calls).toEqual([
      ['PAT', true, 'off'],
      ['PAT', true, 'all'],
    ])
    expect(labelled(patio, 'Repeat all')).not.toBeNull()
  })

  test('a play mode that fails goes back to the state and says why', async () => {
    const request = deferred()
    api.setCrossfade.mockReturnValueOnce(request.promise)
    render(home())
    click(labelled(card('Patio'), 'Crossfade'))
    expect(pressed(card('Patio'), 'Crossfade')).toBe('true')
    request.reject(new ApiError(503, 'unreachable', 'Patio'))
    await settled()
    expect(pressed(card('Patio'), 'Crossfade')).toBe('false')
    expect(toast()).toBe("Patio isn't responding")
  })

  test('a station has no shuffle or repeat; crossfade and the sleep timer still work', () => {
    render(home({ patio: { track: track({ station: 'Example FM' }) } }))
    const patio = card('Patio')
    expect(labelled(patio, 'Shuffle').disabled).toBe(true)
    expect(labelled(patio, 'Repeat off').disabled).toBe(true)
    expect(labelled(patio, 'Crossfade').disabled).toBe(false)
    expect(sleepButton(patio).disabled).toBe(false)
    expect(labelled(card('Living Room'), 'Shuffle').disabled).toBe(false)
  })

  test('a mode the hub could not read (null) is off limits, the others are not', () => {
    render(home({ patio: { shuffle: null, repeat: null, crossfade: null } }))
    const patio = card('Patio')
    expect(labelled(patio, 'Shuffle').disabled).toBe(true)
    expect(pressed(patio, 'Shuffle')).toBe('false')
    expect(labelled(patio, 'Repeat').disabled).toBe(true)
    expect(labelled(patio, 'Crossfade').disabled).toBe(true)
    expect(sleepButton(patio).disabled).toBe(false)
  })

  test('an offline coordinator: they are all off limits', () => {
    render(home({ rooms: { LR: { online: false } } }))
    const living = card('Living Room')
    for (const label of ['Shuffle', 'Repeat off', 'Crossfade']) {
      expect(labelled(living, label).disabled).toBe(true)
    }
    expect(sleepButton(living).disabled).toBe(true)
  })

  test('Sleep offers 15 to 90 minutes; one is sent, shown at once, and the choice closes', () => {
    render(home())
    const living = card('Living Room')
    expect(sleepAfter(living)).toBeNull()
    click(sleepButton(living))
    expect(sleepButton(living).getAttribute('aria-expanded')).toBe('true')
    const choices = [...sleepAfter(living).querySelectorAll('button')].map((b) => b.textContent)
    expect(choices).toEqual(['15 min', '30 min', '45 min', '60 min', '90 min']) // no timer to cancel
    api.setSleepTimer.mockReturnValueOnce(deferred().promise)
    click(withText(sleepAfter(living), 'button', '30 min'))
    expect(api.setSleepTimer).toHaveBeenCalledWith('LR', 30)
    expect(sleepAfter(living)).toBeNull()
    expect(sleepButton(living).getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(sleepButton(living))
    expect(sleepButton(living).textContent.trim()).toBe('30 min')
  })

  test('a running timer can be turned off', () => {
    render(home({ living: { sleep_remaining_s: 600 } }))
    const living = card('Living Room')
    click(sleepButton(living))
    const off = labelled(sleepAfter(living), 'Turn off timer')
    expect(off.textContent.trim()).toBe('Turn off')
    click(off)
    expect(api.setSleepTimer).toHaveBeenCalledWith('LR', null)
  })

  test('the time left counts down between readings, and each reading starts it again', () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    render(home({ living: { sleep_remaining_s: 125 } }))
    const label = () => sleepButton(card('Living Room')).textContent.trim()
    expect(label()).toBe('3 min')
    vi.advanceTimersByTime(6000)
    flushSync()
    expect(label()).toBe('2 min') // 119 s left
    vi.advanceTimersByTime(119000)
    flushSync()
    expect(label()).toBe('Sleep') // run out: the speakers stop

    live.set(home({ living: { sleep_remaining_s: 1800 } }))
    flushSync()
    expect(label()).toBe('30 min')
    vi.advanceTimersByTime(300000)
    flushSync()
    expect(label()).toBe('25 min')
    live.set(home({ living: { sleep_remaining_s: 1800 } })) // set again: the same value, later
    flushSync()
    expect(label()).toBe('30 min')
  })
})
