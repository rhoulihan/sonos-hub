import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { display } from '../lib/display.svelte.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import Picker from './Picker.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getFavorites: vi.fn(),
  getStations: vi.fn(),
  playFavorite: vi.fn(),
  playStation: vi.fn(),
  getSpotifyList: vi.fn(),
  playSpotify: vi.fn(),
}))

const FAVORITES = [
  { id: 'FV:2/1', title: 'Morning Jazz', art_url: 'http://example.com/jazz.jpg' },
  { id: 'FV:2/2', title: 'Example Radio', art_url: null },
]
const STATIONS = [
  { id: 7, name: 'Example FM', url: 'http://example.com/s', logo_url: 'http://example.com/l.png' },
  { id: 8, name: 'Test FM', url: 'http://example.com/t', logo_url: null },
]

const MIX = {
  uri: 'spotify:playlist:example000000000000001',
  kind: 'playlist',
  title: 'Example Mix',
  subtitle: 'Demo User',
  art_url: null,
}

let target
let component
let live

async function render(coord = 'LR', state = home()) {
  live = fakeLive(state)
  component = mount(Picker, { target, props: { live, coord } })
  await settle()
}

/** Let pending requests resolve and the page redraw. */
async function settle() {
  await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const tab = (name) =>
  [...target.querySelectorAll('[role=tab]')].find((t) => t.textContent.trim() === name)
const panel = (name) => target.querySelector(`[role=tabpanel][aria-labelledby="${tab(name).id}"]`)
const tile = (root, title) =>
  [...root.querySelectorAll('button')].find((b) => b.textContent.trim() === title)
const toast = () => appToast.text // App.svelte shows it

function click(element) {
  element.click()
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  display.reset()
  location.hash = '#/pick/LR'
  api.getFavorites.mockReset().mockResolvedValue(FAVORITES)
  api.getStations.mockReset().mockResolvedValue(STATIONS)
  api.playFavorite.mockReset().mockResolvedValue(null)
  api.playStation.mockReset().mockResolvedValue(null)
  api.getSpotifyList.mockReset().mockResolvedValue({ items: [MIX], next_offset: null })
  api.playSpotify.mockReset().mockResolvedValue(null)
})

/** Leave the page, as navigating away does. */
function leave() {
  unmount(component)
  component = null
}

afterEach(() => {
  if (component) unmount(component)
  target.remove()
  display.reset()
})

describe('header', () => {
  test('names the group it plays on, coordinator first', async () => {
    await render('LR')
    expect(target.querySelector('h1').textContent).toBe('Music')
    expect(target.textContent).toContain('Plays on Living Room + Den + Kitchen')
  })

  test('a room that leads no group (a stale link): a message and a way back to Rooms', async () => {
    await render('DEN') // in Living Room's group, not its coordinator
    expect(target.textContent).toContain('This group is gone')
    const back = [...target.querySelectorAll('a')].find((a) => a.textContent === 'Back to Rooms')
    expect(back.getAttribute('href')).toBe('#/')
    expect(target.querySelector('[role=tablist]')).toBeNull()
  })

  test('the group goes while the page is open: the same message', async () => {
    await render('PAT')
    const state = home()
    state.groups = [{ ...state.groups[1], room_uuids: ['LR', 'DEN', 'KIT', 'PAT'] }]
    live.set(state)
    flushSync()
    expect(target.textContent).toContain('This group is gone')
  })

  test('no state yet: connecting', async () => {
    await render('LR', null)
    expect(target.textContent).toContain('Connecting')
    expect(target.querySelector('[role=tablist]')).toBeNull()
  })
})

describe('source keys', () => {
  const lit = (name) => tab(name).querySelector('.led').classList.contains('on')

  test('SPOTIFY, FAVES and RADIO, with amber LEDs; Faves is lit as the page opens', async () => {
    await render()
    const keys = [...target.querySelectorAll('[role=tablist][aria-label=Sources] > [role=tab]')]
    expect(keys.map((k) => k.textContent.trim())).toEqual(['Spotify', 'Faves', 'Radio'])
    for (const key of keys) {
      expect(key.classList.contains('key')).toBe(true)
      expect(key.querySelector('.led').classList.contains('amber')).toBe(true)
    }
    expect([lit('Spotify'), lit('Faves'), lit('Radio')]).toEqual([false, true, false])
    click(tab('Radio'))
    expect([lit('Spotify'), lit('Faves'), lit('Radio')]).toEqual([false, false, true])
    expect(tab('Radio').getAttribute('aria-selected')).toBe('true')
  })

  test('a row on a panel: 40 px art, then the title', async () => {
    await render()
    const row = tile(panel('Faves'), 'Morning Jazz')
    expect(row.closest('.panel')).not.toBeNull()
    expect(row.querySelector('.art-box img')).not.toBeNull()
    expect(row.querySelector('.row-title').textContent).toBe('Morning Jazz')
  })
})

describe("the display's context", () => {
  const TO_LIVING = 'TO ▶ LIVING ROOM+DEN+KITCHEN'

  test('Faves, as the page opens: the source, the rooms it plays to, and how many', async () => {
    await render('LR')
    expect(display.context).toEqual(['SOURCE: FAVORITES', TO_LIVING, '2 FAVORITES'])
  })

  test('Radio: its stations', async () => {
    api.getStations.mockResolvedValue(STATIONS.slice(0, 1))
    await render('LR')
    click(tab('Radio'))
    expect(display.context).toEqual(['SOURCE: RADIO', TO_LIVING, '1 STATION'])
  })

  test("Spotify: the list open and how many it has; it follows the list's key", async () => {
    await render('LR')
    click(tab('Spotify'))
    expect(display.context).toEqual(['SOURCE: SPOTIFY', TO_LIVING, 'RECENT'])
    await settle()
    expect(display.context).toEqual(['SOURCE: SPOTIFY', TO_LIVING, 'RECENT · 1 ITEM'])
    click(tab('Lists'))
    await settle()
    expect(display.context).toEqual(['SOURCE: SPOTIFY', TO_LIVING, 'LISTS · 1 PLAYLIST'])
    click(tab('Faves'))
    expect(display.context).toEqual(['SOURCE: FAVORITES', TO_LIVING, '2 FAVORITES'])
  })

  test('a list still loading, or one that failed: no count', async () => {
    const favorites = deferred()
    api.getFavorites.mockReturnValue(favorites.promise)
    api.getStations.mockRejectedValue(new ApiError(0, 'network'))
    await render('LR')
    expect(display.context).toEqual(['SOURCE: FAVORITES', TO_LIVING])
    click(tab('Radio'))
    expect(display.context).toEqual(['SOURCE: RADIO', TO_LIVING])
  })

  test('a group of one names its room; a regroup is followed', async () => {
    await render('PAT')
    expect(display.context[1]).toBe('TO ▶ PATIO')
    const state = home()
    state.groups[0].room_uuids = ['PAT', 'KIT']
    state.groups[1].room_uuids = ['LR', 'DEN']
    live.set(state)
    flushSync()
    expect(display.context[1]).toBe('TO ▶ PATIO+KITCHEN')
  })

  test('none for a group that is gone, nor once the page goes', async () => {
    await render('DEN')
    expect(display.context).toBe(null)
    leave()
    await render('LR')
    expect(display.context).not.toBe(null)
    leave()
    expect(display.context).toBe(null)
  })
})

describe('favorites', () => {
  test('the first tab: a tile per favorite, with its art or a placeholder', async () => {
    await render()
    expect(tab('Faves').getAttribute('aria-selected')).toBe('true')
    expect(panel('Faves').hidden).toBe(false)
    expect(panel('Radio').hidden).toBe(true)
    const jazz = tile(panel('Faves'), 'Morning Jazz')
    expect(jazz.querySelector('img').getAttribute('src')).toBe('http://example.com/jazz.jpg')
    expect(tile(panel('Faves'), 'Example Radio').querySelector('img')).toBeNull()
  })

  test('tapping one plays it on the group, then goes back to Rooms', async () => {
    await render('LR')
    click(tile(panel('Faves'), 'Morning Jazz'))
    await settle()
    expect(api.playFavorite).toHaveBeenCalledWith('LR', 'FV:2/1')
    expect(location.hash).toBe('#/')
  })

  test('none: says where they come from', async () => {
    api.getFavorites.mockResolvedValue([])
    await render()
    expect(panel('Faves').textContent).toContain('No Sonos favorites')
  })
})

describe('radio', () => {
  test('the Radio tab: a tile per station, with its logo or a placeholder', async () => {
    await render()
    click(tab('Radio'))
    expect(tab('Radio').getAttribute('aria-selected')).toBe('true')
    expect(tab('Faves').getAttribute('aria-selected')).toBe('false')
    expect(panel('Radio').hidden).toBe(false)
    expect(panel('Faves').hidden).toBe(true)
    const example = tile(panel('Radio'), 'Example FM')
    expect(example.querySelector('img').getAttribute('src')).toBe('http://example.com/l.png')
    expect(tile(panel('Radio'), 'Test FM').querySelector('img')).toBeNull()
  })

  test('tapping a station plays it on the group, then goes back to Rooms', async () => {
    await render('PAT')
    click(tab('Radio'))
    click(tile(panel('Radio'), 'Test FM'))
    await settle()
    expect(api.playStation).toHaveBeenCalledWith('PAT', 8)
    expect(location.hash).toBe('#/')
  })

  test('none: links to Settings to add one', async () => {
    api.getStations.mockResolvedValue([])
    await render()
    click(tab('Radio'))
    expect(panel('Radio').textContent).toContain('No radio stations yet')
    expect(panel('Radio').querySelector('a').getAttribute('href')).toBe('#/settings')
  })
})

describe('spotify', () => {
  const spotifyTile = (title) =>
    [...panel('Spotify').querySelectorAll('li')].find((li) => li.textContent.includes(title))
  const sources = () => target.querySelectorAll('[role=tablist][aria-label=Sources] > [role=tab]')

  test('the first key; Spotify is asked nothing until it is opened, then once', async () => {
    await render()
    expect([...sources()].map((t) => t.textContent.trim())).toEqual(['Spotify', 'Faves', 'Radio'])
    expect(panel('Spotify').hidden).toBe(true)
    expect(api.getSpotifyList).not.toHaveBeenCalled()

    click(tab('Spotify'))
    await settle()
    expect(tab('Spotify').getAttribute('aria-selected')).toBe('true')
    expect(panel('Spotify').hidden).toBe(false)
    expect(panel('Faves').hidden).toBe(true)
    expect(api.getSpotifyList).toHaveBeenCalledExactlyOnceWith('recent', 0)
    expect(spotifyTile('Example Mix')).toBeDefined()

    click(tab('Faves'))
    click(tab('Spotify'))
    await settle()
    expect(api.getSpotifyList).toHaveBeenCalledOnce() // kept while the picker is open
  })

  test('a tile plays on the group, then goes back to Rooms', async () => {
    await render('PAT')
    click(tab('Spotify'))
    await settle()
    click(spotifyTile('Example Mix').querySelector('button'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledWith('PAT', MIX, 'replace')
    expect(location.hash).toBe('#/')
  })

  test("queueing names the group's coordinator", async () => {
    await render('LR')
    click(tab('Spotify'))
    await settle()
    click(spotifyTile('Example Mix').querySelector('[aria-label="More options for Example Mix"]'))
    click(tile(spotifyTile('Example Mix'), 'Play next'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledWith('LR', MIX, 'next')
    expect(toast()).toBe("Added to Living Room's queue")
  })
})

describe('errors', () => {
  test('a play that fails: a toast says why, and the picker stays', async () => {
    api.playFavorite.mockRejectedValue(new ApiError(503, 'unreachable', 'Living Room'))
    await render('LR')
    click(tile(panel('Faves'), 'Morning Jazz'))
    await settle()
    expect(toast()).toBe("Living Room isn't responding")
    expect(location.hash).toBe('#/pick/LR')
  })

  test('a source that cannot play here: the 409 is said plainly', async () => {
    api.playFavorite.mockRejectedValue(new ApiError(409, 'not_supported'))
    await render('LR')
    click(tile(panel('Faves'), 'Example Radio'))
    await settle()
    expect(toast()).toBe("That isn't supported for this source")
  })

  test('taps while a play is under way are ignored', async () => {
    const play = deferred()
    api.playFavorite.mockReturnValue(play.promise)
    await render('LR')
    click(tile(panel('Faves'), 'Morning Jazz'))
    click(tile(panel('Faves'), 'Example Radio'))
    expect(api.playFavorite).toHaveBeenCalledOnce()
    expect(tile(panel('Faves'), 'Morning Jazz').getAttribute('aria-busy')).toBe('true')
    play.resolve(null)
    await settle()
    expect(location.hash).toBe('#/')
  })

  test('a play that ends after the page is gone does not navigate', async () => {
    const play = deferred()
    api.playFavorite.mockReturnValue(play.promise)
    await render('LR')
    click(tile(panel('Faves'), 'Morning Jazz'))
    leave() // e.g. Settings was tapped meanwhile
    location.hash = '#/settings'
    play.resolve(null)
    await settle()
    expect(location.hash).toBe('#/settings')
  })

  test('a play that fails after the page is gone: still toasted, no navigation', async () => {
    const play = deferred()
    api.playFavorite.mockReturnValue(play.promise)
    await render('LR')
    click(tile(panel('Faves'), 'Morning Jazz'))
    leave()
    location.hash = '#/settings'
    play.reject(new ApiError(503, 'unreachable', 'Living Room'))
    await settle()
    expect(toast()).toBe("Living Room isn't responding")
    expect(location.hash).toBe('#/settings')
  })

  test('a list that fails to load says why, and can be tried again', async () => {
    api.getStations.mockRejectedValueOnce(new ApiError(0, 'network'))
    await render()
    click(tab('Radio'))
    expect(panel('Radio').textContent).toContain("Can't reach the hub")
    click(tile(panel('Radio'), 'Try again'))
    await settle()
    expect(tile(panel('Radio'), 'Example FM')).toBeDefined()
    expect(api.getStations).toHaveBeenCalledTimes(2)
  })
})
