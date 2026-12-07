import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home, track } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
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

function render(state) {
  live = fakeLive(state)
  component = mount(Rooms, { target, props: { live } })
  flushSync()
}

const cards = () => [...target.querySelectorAll('article')]
const card = (name) => cards().find((a) => a.querySelector('h2').textContent.startsWith(name))
const labelled = (root, label) => root.querySelector(`[aria-label="${label}"]`)
const withText = (root, selector, text) =>
  [...root.querySelectorAll(selector)].find((e) => e.textContent.trim() === text)
const toast = () => appToast.text // App.svelte shows it

function click(element) {
  element.click()
  flushSync()
}

function slide(slider, value) {
  slider.value = String(value)
  slider.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  vi.clearAllMocks()
  appToast.clear()
})

afterEach(() => {
  unmount(component)
  target.remove()
  vi.useRealTimers()
})

describe('cards', () => {
  test('one card per group, ordered by coordinator name, its rooms in the title', () => {
    render(home())
    expect(cards().map((a) => a.querySelector('h2').textContent)).toEqual([
      'Living Room + Den + Kitchen',
      'Patio',
    ])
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

    click(withText(living, 'button', 'Rooms'))
    expect(labelled(living, 'Living Room volume').disabled).toBe(true)
    expect(labelled(living, 'Den volume').disabled).toBe(false)
    click(labelled(living, 'Mute Den'))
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

  test("an offline member is marked in its card's room list, its controls off", () => {
    render(home({ rooms: { KIT: { online: false } } }))
    const living = card('Living Room')
    click(withText(living, 'button', 'Rooms'))
    const kitchen = [...living.querySelectorAll('li')].find((li) => li.textContent.includes('Kitchen'))
    expect(kitchen.textContent).toContain('Offline')
    expect(kitchen.classList.contains('offline')).toBe(true)
    expect(labelled(living, 'Kitchen volume').disabled).toBe(true)
    expect(labelled(living, 'Mute Kitchen').disabled).toBe(true)
    expect(labelled(living, 'Den volume').disabled).toBe(false)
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
    const living = card('Living Room')
    click(withText(living, 'button', 'Rooms'))
    expect(labelled(living, 'Mute Den').getAttribute('aria-pressed')).toBe('true')
    click(labelled(living, 'Mute Kitchen'))
    click(labelled(living, 'Mute Den'))
    expect(api.setMute).toHaveBeenCalledWith('KIT', true)
    expect(api.setMute).toHaveBeenCalledWith('DEN', false)
  })

  test('a room slider sets that room', () => {
    render(home())
    const living = card('Living Room')
    click(withText(living, 'button', 'Rooms'))
    slide(labelled(living, 'Den volume'), 45)
    expect(api.setRoomVolume).toHaveBeenCalledWith('DEN', 45)
  })

  test('a slider gone mid-send still sends its value but reports nothing', async () => {
    let fail
    api.setRoomVolume.mockImplementation(() => new Promise((_, reject) => (fail = reject)))
    render(home())
    const living = card('Living Room')
    click(withText(living, 'button', 'Rooms'))
    slide(labelled(living, 'Den volume'), 45)
    click(withText(living, 'button', 'Rooms')) // the list closes: its sliders are destroyed
    expect(labelled(living, 'Den volume')).toBeNull()
    fail(new ApiError(503, 'unreachable', 'Den'))
    await new Promise((resolve) => setTimeout(resolve, 200))
    flushSync()
    expect(api.setRoomVolume).toHaveBeenCalledWith('DEN', 45)
    expect(toast()).toBe('')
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

  test('mute shows at once, and goes back if it fails', async () => {
    const request = deferred()
    api.setMute.mockReturnValueOnce(request.promise)
    render(home())
    const living = card('Living Room')
    click(withText(living, 'button', 'Rooms'))
    click(labelled(living, 'Mute Den'))
    expect(api.setMute).toHaveBeenCalledWith('DEN', true)
    expect(labelled(living, 'Mute Den').getAttribute('aria-pressed')).toBe('true')
    expect(labelled(living, 'Mute Kitchen').getAttribute('aria-pressed')).toBe('false')
    request.reject(new ApiError(503, 'unreachable', 'Den'))
    await settled()
    expect(labelled(living, 'Mute Den').getAttribute('aria-pressed')).toBe('false')
    expect(toast()).toBe("Den isn't responding")
  })

  test('mute that succeeds: the state wins once it settles', async () => {
    const request = deferred()
    api.setMute.mockReturnValueOnce(request.promise)
    render(home())
    const living = card('Living Room')
    click(withText(living, 'button', 'Rooms'))
    click(labelled(living, 'Mute Den'))
    live.set(home({ rooms: { DEN: { muted: true } } }))
    request.resolve(null)
    await settled()
    expect(labelled(living, 'Mute Den').getAttribute('aria-pressed')).toBe('true')
    live.set(home()) // unmuted from the Sonos app
    flushSync()
    expect(labelled(living, 'Mute Den').getAttribute('aria-pressed')).toBe('false')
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
