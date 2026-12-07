import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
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

const tab = (name) => [...target.querySelectorAll('[role=tab]')].find((t) => t.textContent === name)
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

describe('favorites', () => {
  test('the first tab: a tile per favorite, with its art or a placeholder', async () => {
    await render()
    expect(tab('Favorites').getAttribute('aria-selected')).toBe('true')
    expect(panel('Favorites').hidden).toBe(false)
    expect(panel('Radio').hidden).toBe(true)
    const jazz = tile(panel('Favorites'), 'Morning Jazz')
    expect(jazz.querySelector('img').getAttribute('src')).toBe('http://example.com/jazz.jpg')
    expect(tile(panel('Favorites'), 'Example Radio').querySelector('img')).toBeNull()
  })

  test('tapping one plays it on the group, then goes back to Rooms', async () => {
    await render('LR')
    click(tile(panel('Favorites'), 'Morning Jazz'))
    await settle()
    expect(api.playFavorite).toHaveBeenCalledWith('LR', 'FV:2/1')
    expect(location.hash).toBe('#/')
  })

  test('none: says where they come from', async () => {
    api.getFavorites.mockResolvedValue([])
    await render()
    expect(panel('Favorites').textContent).toContain('No Sonos favorites')
  })
})

describe('radio', () => {
  test('the Radio tab: a tile per station, with its logo or a placeholder', async () => {
    await render()
    click(tab('Radio'))
    expect(tab('Radio').getAttribute('aria-selected')).toBe('true')
    expect(tab('Favorites').getAttribute('aria-selected')).toBe('false')
    expect(panel('Radio').hidden).toBe(false)
    expect(panel('Favorites').hidden).toBe(true)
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

  test('the third tab; Spotify is asked nothing until it is opened, then once', async () => {
    await render()
    expect([...sources()].map((t) => t.textContent.trim())).toEqual([
      'Favorites',
      'Radio',
      'Spotify',
    ])
    expect(panel('Spotify').hidden).toBe(true)
    expect(api.getSpotifyList).not.toHaveBeenCalled()

    click(tab('Spotify'))
    await settle()
    expect(tab('Spotify').getAttribute('aria-selected')).toBe('true')
    expect(panel('Spotify').hidden).toBe(false)
    expect(panel('Favorites').hidden).toBe(true)
    expect(api.getSpotifyList).toHaveBeenCalledExactlyOnceWith('recent', 0)
    expect(spotifyTile('Example Mix')).toBeDefined()

    click(tab('Favorites'))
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
    expect(api.playSpotify).toHaveBeenCalledWith('PAT', MIX.uri, 'replace')
    expect(location.hash).toBe('#/')
  })

  test("queueing names the group's coordinator", async () => {
    await render('LR')
    click(tab('Spotify'))
    await settle()
    click(spotifyTile('Example Mix').querySelector('[aria-label="More options for Example Mix"]'))
    click(tile(spotifyTile('Example Mix'), 'Play next'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledWith('LR', MIX.uri, 'next')
    expect(toast()).toBe("Added to Living Room's queue")
  })
})

describe('errors', () => {
  test('a play that fails: a toast says why, and the picker stays', async () => {
    api.playFavorite.mockRejectedValue(new ApiError(503, 'unreachable', 'Living Room'))
    await render('LR')
    click(tile(panel('Favorites'), 'Morning Jazz'))
    await settle()
    expect(toast()).toBe("Living Room isn't responding")
    expect(location.hash).toBe('#/pick/LR')
  })

  test('a source that cannot play here: the 409 is said plainly', async () => {
    api.playFavorite.mockRejectedValue(new ApiError(409, 'not_supported'))
    await render('LR')
    click(tile(panel('Favorites'), 'Example Radio'))
    await settle()
    expect(toast()).toBe("That isn't supported for this source")
  })

  test('taps while a play is under way are ignored', async () => {
    const play = deferred()
    api.playFavorite.mockReturnValue(play.promise)
    await render('LR')
    click(tile(panel('Favorites'), 'Morning Jazz'))
    click(tile(panel('Favorites'), 'Example Radio'))
    expect(api.playFavorite).toHaveBeenCalledOnce()
    expect(tile(panel('Favorites'), 'Morning Jazz').getAttribute('aria-busy')).toBe('true')
    play.resolve(null)
    await settle()
    expect(location.hash).toBe('#/')
  })

  test('a play that ends after the page is gone does not navigate', async () => {
    const play = deferred()
    api.playFavorite.mockReturnValue(play.promise)
    await render('LR')
    click(tile(panel('Favorites'), 'Morning Jazz'))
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
    click(tile(panel('Favorites'), 'Morning Jazz'))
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
