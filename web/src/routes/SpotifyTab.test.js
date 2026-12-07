import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { mountDisplay } from '../../test/display.js'
import { deferred } from '../../test/home.js'
import { reactive } from '../../test/reactive.svelte.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { display } from '../lib/display.svelte.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import SpotifyTab from './SpotifyTab.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getSpotifyList: vi.fn(),
  searchSpotify: vi.fn(),
  playSpotify: vi.fn(),
}))

/** A placeholder Spotify item, as the hub sends it. */
const item = (kind, n, title, subtitle = 'Demo User', art_url = null) => ({
  uri: `spotify:${kind}:example${String(n).padStart(15, '0')}`,
  kind,
  title,
  subtitle,
  art_url,
})
const MIX = item('playlist', 1, 'Example Mix', 'Demo User', 'https://example.com/mix.jpg')
const MORNING = item('playlist', 2, 'Morning Demo')
const ALBUM = item('album', 1, 'Demo Album', 'Demo Artist')
const SONG = item('track', 1, 'Demo Song 1', 'Example Band')
const LIKED = { uri: 'liked', kind: 'liked', title: 'Liked Songs', subtitle: null, art_url: null }
/** Liked's own first tile, Play Liked Songs: uri 'liked', as the hub takes it. */
const likedTile = () => expect.objectContaining({ uri: 'liked', title: 'Play Liked Songs' })
const songs = (from, count) =>
  Array.from({ length: count }, (_, i) => item('track', from + i, `Demo Song ${from + i}`))

const page = (items, next_offset = null) => ({ items, next_offset })
// The library each list serves, by offset.
let library

let target
let component
let props
let screen // the display, where the search form opens
let summary // what the tab last said the display's context should say of it

function render(extra = {}) {
  props = reactive({
    coord: 'LR',
    room: 'Living Room',
    active: true,
    onsummary: (line) => (summary = line),
    ...extra,
  })
  component = mount(SpotifyTab, { target, props })
  flushSync()
}

/** Let pending requests resolve and the tab redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) {
    if (vi.isFakeTimers()) await vi.advanceTimersByTimeAsync(0)
    else await new Promise((resolve) => setTimeout(resolve, 0))
  }
  flushSync()
}

const text = (node = target) => node.textContent.replace(/\s+/g, ' ')
const views = () => [...target.querySelectorAll('[role=tab]')]
const view = (name) => views().find((t) => t.textContent.trim() === name)
const panel = (name) => target.querySelector(`[role=tabpanel][aria-labelledby="${view(name).id}"]`)
const titles = (root) => [...root.querySelectorAll('.row-title')].map((t) => t.textContent)
const cell = (root, title) =>
  [...root.querySelectorAll('li')].find(
    (li) => li.querySelector('.row-title')?.textContent === title,
  )
const tile = (root, title) => cell(root, title).querySelector('button')
const more = (root, title) =>
  cell(root, title).querySelector(`[aria-label="More options for ${title}"]`)
const button = (root, label) =>
  [...root.querySelectorAll('button')].find((b) => b.textContent.trim() === label)
const menu = (root, title) => cell(root, title).querySelector('[role=group]')
const toast = () => appToast.text // App.svelte shows it

function click(element) {
  element.click()
  flushSync()
}

/** The start of a tap (or a click, or a scroll) on `element`. */
function pointerDown(element) {
  element.dispatchEvent(new Event('pointerdown', { bubbles: true }))
  flushSync()
}

function key(element, name) {
  element.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }))
  flushSync()
}

async function open(name) {
  click(view(name))
  await settle()
}

/** Leave the page, as navigating away does. */
function leave() {
  unmount(component)
  component = null
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  display.reset()
  screen = mountDisplay()
  summary = undefined
  location.hash = '#/pick/LR'
  library = {
    recent: { 0: page([MIX, LIKED, ALBUM, SONG]) },
    playlists: { 0: page([MIX, MORNING]) },
    albums: { 0: page([ALBUM]) },
    liked: { 0: page(songs(1, 3)) },
  }
  api.getSpotifyList.mockReset().mockImplementation(async (list, offset) => library[list][offset])
  api.searchSpotify.mockReset().mockResolvedValue({ tracks: [], albums: [], playlists: [] })
  api.playSpotify.mockReset().mockResolvedValue(null)
})

afterEach(() => {
  if (component) unmount(component)
  target.remove()
  screen.destroy()
  display.reset()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('lists', () => {
  test('Recent is open first and read at once; each other list is read once first opened', async () => {
    render()
    await settle()
    expect(views().map((t) => t.textContent.trim())).toEqual([
      'Recent',
      'Lists',
      'Albums',
      'Liked',
      'Search',
    ])
    expect(view('Recent').getAttribute('aria-selected')).toBe('true')
    expect(api.getSpotifyList).toHaveBeenCalledExactlyOnceWith('recent', 0)

    await open('Lists')
    expect(view('Lists').getAttribute('aria-selected')).toBe('true')
    expect(view('Recent').getAttribute('aria-selected')).toBe('false')
    expect(panel('Lists').hidden).toBe(false)
    expect(panel('Recent').hidden).toBe(true)
    expect(api.getSpotifyList).toHaveBeenLastCalledWith('playlists', 0)
    await open('Recent')
    await open('Lists')
    expect(api.getSpotifyList).toHaveBeenCalledTimes(2) // kept, not read again
    expect(titles(panel('Lists'))).toEqual(['Example Mix', 'Morning Demo'])
  })

  test('Loading… until the list comes (a cold Recent takes seconds)', async () => {
    const recent = deferred()
    api.getSpotifyList.mockReturnValueOnce(recent.promise)
    render()
    await settle()
    expect(text(panel('Recent'))).toContain('Loading…')
    recent.resolve(page([MIX]))
    await settle()
    expect(text(panel('Recent'))).not.toContain('Loading…')
    expect(titles(panel('Recent'))).toEqual(['Example Mix'])
  })

  test('a tile shows the art, or a placeholder, the title and the subtitle', async () => {
    render()
    await settle()
    expect(tile(panel('Recent'), 'Example Mix').querySelector('img').getAttribute('src')).toBe(
      'https://example.com/mix.jpg',
    )
    expect(tile(panel('Recent'), 'Demo Album').querySelector('img')).toBeNull()
    expect(text(tile(panel('Recent'), 'Demo Album'))).toContain('Demo Artist')
    expect(text(tile(panel('Recent'), 'Liked Songs')).trim()).toBe('Liked Songs')
  })

  test('Liked starts with a tile that plays Liked Songs', async () => {
    render()
    await open('Liked')
    expect(titles(panel('Liked'))).toEqual([
      'Play Liked Songs',
      'Demo Song 1',
      'Demo Song 2',
      'Demo Song 3',
    ])
    click(tile(panel('Liked'), 'Play Liked Songs'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledWith('LR', likedTile(), 'replace')
  })

  test('Load more adds the next page below; after the last page there is none', async () => {
    library.liked = { 0: page(songs(1, 50), 50), 50: page(songs(51, 25)) }
    render()
    await open('Liked')
    expect(titles(panel('Liked'))).toHaveLength(51)
    click(button(panel('Liked'), 'Load more'))
    await settle()
    expect(api.getSpotifyList).toHaveBeenLastCalledWith('liked', 50)
    expect(titles(panel('Liked'))).toHaveLength(76)
    expect(titles(panel('Liked')).at(-1)).toBe('Demo Song 75')
    expect(button(panel('Liked'), 'Load more')).toBeUndefined()
  })

  test('Load more tapped twice asks once', async () => {
    const next = deferred()
    library.playlists = { 0: page([MIX], 50), 50: next.promise }
    render()
    await open('Lists')
    click(button(panel('Lists'), 'Load more'))
    expect(button(panel('Lists'), 'Load more').getAttribute('aria-busy')).toBe('true')
    click(button(panel('Lists'), 'Load more'))
    next.resolve(page([MORNING]))
    await settle()
    expect(api.getSpotifyList.mock.calls.filter(([list]) => list === 'playlists')).toEqual([
      ['playlists', 0],
      ['playlists', 50],
    ])
    expect(titles(panel('Lists'))).toEqual(['Example Mix', 'Morning Demo'])
  })

  test('an item a later page repeats (the library changed meanwhile) shows once', async () => {
    library.playlists = { 0: page([MIX, MORNING], 50), 50: page([MORNING, ALBUM]) }
    render()
    await open('Lists')
    click(button(panel('Lists'), 'Load more'))
    await settle()
    expect(titles(panel('Lists'))).toEqual(['Example Mix', 'Morning Demo', 'Demo Album'])
  })

  test('a list that fails says why, and Try again reads it again', async () => {
    api.getSpotifyList.mockRejectedValueOnce(new ApiError(503, 'spotify_busy'))
    render()
    await settle()
    expect(text(panel('Recent'))).toContain(
      "Spotify isn't answering just now: try again in a minute",
    )
    click(button(panel('Recent'), 'Try again'))
    await settle()
    expect(titles(panel('Recent'))).toContain('Example Mix')
  })

  test('a later page that fails: the items stay, and Try again asks for that page', async () => {
    library.playlists = { 0: page([MIX], 50), 50: page([MORNING]) }
    render()
    await open('Lists')
    api.getSpotifyList.mockRejectedValueOnce(new ApiError(0, 'network'))
    click(button(panel('Lists'), 'Load more'))
    await settle()
    expect(titles(panel('Lists'))).toEqual(['Example Mix'])
    expect(text(panel('Lists'))).toContain("Can't reach the hub")
    expect(button(panel('Lists'), 'Load more')).toBeUndefined()
    click(button(panel('Lists'), 'Try again'))
    await settle()
    expect(api.getSpotifyList).toHaveBeenLastCalledWith('playlists', 50)
    expect(titles(panel('Lists'))).toEqual(['Example Mix', 'Morning Demo'])
  })

  test.each([
    ['Recent', 'recent', 'Nothing played on Spotify lately.'],
    ['Lists', 'playlists', 'No playlists in your Spotify library.'],
    ['Albums', 'albums', 'No saved albums in your Spotify library.'],
    ['Liked', 'liked', 'No liked songs yet.'],
  ])('%s, empty: says so', async (name, list, empty) => {
    library[list] = { 0: page([]) }
    render()
    await open(name)
    expect(text(panel(name))).toContain(empty)
    expect(titles(panel(name))).toEqual([])
  })
})

describe('keys and rows', () => {
  const lit = (name) => view(name).querySelector('.led').classList.contains('on')

  test('the sub-keys are small keys with green LEDs, the open list lit', async () => {
    render()
    await settle()
    for (const key of views()) {
      expect(key.classList.contains('key')).toBe(true)
      expect(key.classList.contains('sm')).toBe(true)
      expect(key.querySelector('.led').classList.contains('green')).toBe(true)
    }
    expect(views().map((key) => lit(key.textContent.trim()))).toEqual([
      true,
      false,
      false,
      false,
      false,
    ])
    await open('Albums')
    expect(lit('Albums')).toBe(true)
    expect(lit('Recent')).toBe(false)
  })

  test('a row on a panel: 40 px art, the title and subtitle, and a ⋯ key', async () => {
    render()
    await settle()
    const row = cell(panel('Recent'), 'Demo Album')
    expect(row.closest('.panel')).not.toBeNull()
    expect(row.querySelector('.art-box')).not.toBeNull()
    expect(row.querySelector('.row-sub').textContent).toBe('Demo Artist')
    expect(more(panel('Recent'), 'Demo Album').classList.contains('key')).toBe(true)
  })
})

describe("the display's context line", () => {
  test('the list open and how many it has; more pages to come show as +', async () => {
    library.liked = { 0: page(songs(1, 50), 50), 50: page(songs(51, 25)) }
    render()
    expect(summary).toBe('RECENT') // still loading
    await settle()
    expect(summary).toBe('RECENT · 4 ITEMS')
    await open('Lists')
    expect(summary).toBe('LISTS · 2 PLAYLISTS')
    await open('Albums')
    expect(summary).toBe('ALBUMS · 1 ALBUM')
    await open('Liked')
    expect(summary).toBe('LIKED · 50+ SONGS')
    click(button(panel('Liked'), 'Load more'))
    await settle()
    expect(summary).toBe('LIKED · 75 SONGS')
  })

  test('a list that failed: no count', async () => {
    api.getSpotifyList.mockRejectedValueOnce(new ApiError(503, 'spotify_busy'))
    render()
    await settle()
    expect(summary).toBe('RECENT')
  })

  test('Search: no count until a search has answered, then its results', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    api.searchSpotify.mockResolvedValue({ tracks: [SONG], albums: [ALBUM], playlists: [] })
    render()
    await open('Search')
    expect(summary).toBe('SEARCH')
    screen.type('demo')
    await vi.advanceTimersByTimeAsync(300)
    await settle()
    expect(summary).toBe('SEARCH · 2 RESULTS')
  })

  test('signed out, or not set up: says so', async () => {
    api.getSpotifyList.mockRejectedValue(new ApiError(409, 'spotify_not_connected'))
    render()
    await settle()
    expect(summary).toBe('NOT CONNECTED')
    leave()
    api.getSpotifyList.mockRejectedValue(new ApiError(409, 'spotify_not_configured'))
    render()
    await settle()
    expect(summary).toBe('NOT SET UP')
  })
})

describe('the search form in the display', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })

  async function searched(words) {
    render()
    await open('Search')
    screen.type(words)
    await vi.advanceTimersByTimeAsync(300)
    await settle()
  }

  test('typing in it searches after the debounce; the results list below', async () => {
    api.searchSpotify.mockResolvedValue({ tracks: [SONG], albums: [], playlists: [] })
    await searched('demo')
    expect(api.searchSpotify).toHaveBeenCalledExactlyOnceWith('demo')
    expect(titles(panel('Search'))).toEqual(['Demo Song 1'])
    expect(display.form).not.toBe(null) // still open, to type more
  })

  test('another key closes it; SEARCH opens it again with the words typed', async () => {
    api.searchSpotify.mockResolvedValue({ tracks: [SONG], albums: [], playlists: [] })
    await searched('demo')
    await open('Recent')
    expect(display.form).toBe(null)
    await open('Search')
    expect(screen.entry().value).toBe('demo')
    expect(titles(panel('Search'))).toEqual(['Demo Song 1'])
    expect(api.searchSpotify).toHaveBeenCalledOnce() // not asked again
  })

  test('CANCEL closes it; the results stay, and focus goes back to SEARCH', async () => {
    api.searchSpotify.mockResolvedValue({ tracks: [SONG], albums: [], playlists: [] })
    render()
    view('Search').focus()
    await open('Search')
    screen.type('demo')
    await vi.advanceTimersByTimeAsync(300)
    await settle()
    click(screen.key('Cancel'))
    expect(display.form).toBe(null)
    expect(titles(panel('Search'))).toEqual(['Demo Song 1'])
    expect(document.activeElement).toBe(view('Search'))
  })

  test('closed, with nothing found yet: a hint says where to type', async () => {
    render()
    await open('Search')
    expect(text(panel('Search'))).not.toContain('Choose Search')
    click(screen.key('Cancel'))
    expect(text(panel('Search'))).toContain('Choose Search to type what to find')
  })

  test('another source chosen (the tab hidden): it closes', async () => {
    render()
    await open('Search')
    props.active = false
    flushSync()
    expect(display.form).toBe(null)
  })

  test('the page gone: it closes', async () => {
    render()
    await open('Search')
    leave()
    expect(display.form).toBe(null)
  })

  test('refused for want of a sign-in: it closes with the lists', async () => {
    api.searchSpotify.mockRejectedValue(new ApiError(409, 'spotify_not_connected'))
    await searched('demo')
    expect(display.form).toBe(null)
  })

  test('a Play next that fails is said in its title line; the field is not marked', async () => {
    api.searchSpotify.mockResolvedValue({ tracks: [SONG], albums: [], playlists: [] })
    api.playSpotify.mockRejectedValue(new ApiError(503, 'unreachable', 'Living Room'))
    await searched('demo')
    click(more(panel('Search'), 'Demo Song 1'))
    click(button(menu(panel('Search'), 'Demo Song 1'), 'Play next'))
    await settle()
    expect(display.form).not.toBe(null)
    expect(appToast.text).toBe("Living Room isn't responding")
    expect(document.querySelector('.display [role=alert]').textContent).toBe(
      "Living Room isn't responding",
    )
    expect(screen.entry().getAttribute('aria-invalid')).toBe(null)
    expect(screen.entry().value).toBe('demo')
  })

  test('a form opened elsewhere is not closed by the tab', async () => {
    render()
    await open('Search')
    const close = display.openForm({ title: 'OTHER' })
    await open('Recent')
    expect(display.form?.title).toBe('OTHER')
    close()
  })
})

describe('playing', () => {
  test('a tap plays it on the group in place of the queue, then goes back to Rooms', async () => {
    render({ coord: 'PAT', room: 'Patio' })
    await open('Lists')
    click(tile(panel('Lists'), 'Morning Demo'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledExactlyOnceWith('PAT', MORNING, 'replace')
    expect(location.hash).toBe('#/')
  })

  test("Recent's Liked Songs plays Liked Songs", async () => {
    render()
    await settle()
    click(tile(panel('Recent'), 'Liked Songs'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledWith('LR', LIKED, 'replace')
  })

  test.each([
    ['a tap', null, 'replace'],
    ['Play next', 'Play next', 'next'],
    ['Add to queue', 'Add to queue', 'end'],
  ])('%s sends the tile: its title, subtitle and art, for Recent', async (_, choice, mode) => {
    render()
    await settle()
    if (choice) {
      click(more(panel('Recent'), 'Example Mix'))
      click(button(menu(panel('Recent'), 'Example Mix'), choice))
    } else {
      click(tile(panel('Recent'), 'Example Mix'))
    }
    await settle()
    const [coord, sent, how] = api.playSpotify.mock.calls[0]
    expect([coord, how]).toEqual(['LR', mode])
    expect(sent).toMatchObject({
      uri: MIX.uri,
      title: 'Example Mix',
      subtitle: 'Demo User',
      art_url: 'https://example.com/mix.jpg',
    })
  })

  test('a tile whose play runs is busy and ignores taps; so does every other tile', async () => {
    const play = deferred()
    api.playSpotify.mockReturnValue(play.promise)
    render()
    await settle()
    click(tile(panel('Recent'), 'Example Mix'))
    expect(tile(panel('Recent'), 'Example Mix').getAttribute('aria-busy')).toBe('true')
    click(tile(panel('Recent'), 'Example Mix'))
    click(tile(panel('Recent'), 'Demo Album'))
    click(more(panel('Recent'), 'Demo Album'))
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(api.playSpotify).toHaveBeenCalledOnce()
    play.resolve(null)
    await settle()
    expect(location.hash).toBe('#/')
  })

  test('a play that fails: a toast says why, the picker stays, and the tile works again', async () => {
    api.playSpotify.mockRejectedValueOnce(new ApiError(409, 'not_supported'))
    render()
    await settle()
    click(tile(panel('Recent'), 'Example Mix'))
    await settle()
    expect(toast()).toBe("That isn't supported for this source")
    expect(location.hash).toBe('#/pick/LR')
    expect(tile(panel('Recent'), 'Example Mix').getAttribute('aria-busy')).toBe('false')
    click(tile(panel('Recent'), 'Example Mix'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledTimes(2)
    expect(location.hash).toBe('#/')
  })

  test('a play that ends after the page is gone does not navigate', async () => {
    const play = deferred()
    api.playSpotify.mockReturnValue(play.promise)
    render()
    await settle()
    click(tile(panel('Recent'), 'Example Mix'))
    leave()
    location.hash = '#/settings'
    play.resolve(null)
    await settle()
    expect(location.hash).toBe('#/settings')
  })

  test('a play that fails after the page is gone: still toasted', async () => {
    const play = deferred()
    api.playSpotify.mockReturnValue(play.promise)
    render()
    await settle()
    click(tile(panel('Recent'), 'Example Mix'))
    leave()
    location.hash = '#/settings'
    play.reject(new ApiError(503, 'unreachable', 'Living Room'))
    await settle()
    expect(toast()).toBe("Living Room isn't responding")
    expect(location.hash).toBe('#/settings')
  })
})

describe('the ⋯ menu', () => {
  test('⋯ opens Play now, Play next and Add to queue in the tile; focus on the first', async () => {
    render()
    await settle()
    const dots = more(panel('Recent'), 'Demo Album')
    expect(dots.getAttribute('aria-expanded')).toBe('false')
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    click(dots)
    expect(dots.getAttribute('aria-expanded')).toBe('true')
    const choices = menu(panel('Recent'), 'Demo Album')
    expect(choices.getAttribute('aria-label')).toBe('Demo Album')
    expect(dots.getAttribute('aria-controls')).toBe(choices.id)
    expect([...choices.querySelectorAll('button')].map((b) => b.textContent.trim())).toEqual([
      'Play now',
      'Play next',
      'Add to queue',
    ])
    expect(document.activeElement).toBe(button(choices, 'Play now'))
  })

  test.each([
    ['Play next', 'next'],
    ['Add to queue', 'end'],
  ])('%s queues it, says so and stays; focus back on ⋯', async (choice, mode) => {
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    click(button(menu(panel('Recent'), 'Demo Album'), choice))
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(document.activeElement).toBe(more(panel('Recent'), 'Demo Album'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledExactlyOnceWith('LR', ALBUM, mode)
    expect(toast()).toBe("Added to Living Room's queue")
    expect(location.hash).toBe('#/pick/LR')
  })

  test('Play now plays it, as a tap does', async () => {
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    click(button(menu(panel('Recent'), 'Demo Album'), 'Play now'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledExactlyOnceWith('LR', ALBUM, 'replace')
    expect(location.hash).toBe('#/')
  })

  test('Liked Songs can be queued too', async () => {
    render()
    await open('Liked')
    click(more(panel('Liked'), 'Play Liked Songs'))
    click(button(menu(panel('Liked'), 'Play Liked Songs'), 'Add to queue'))
    await settle()
    expect(api.playSpotify).toHaveBeenCalledExactlyOnceWith('LR', likedTile(), 'end')
    // The hub answers at once and queues the songs after: they are on their way.
    expect(toast()).toBe("Adding Liked Songs to Living Room's queue")
  })

  test('⋯ again, or Escape, closes it; focus back on ⋯', async () => {
    render()
    await settle()
    const dots = more(panel('Recent'), 'Demo Album')
    click(dots)
    click(dots)
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(dots.getAttribute('aria-expanded')).toBe('false')

    click(dots)
    key(document.activeElement, 'Escape')
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(document.activeElement).toBe(dots)

    click(dots)
    key(dots, 'Escape') // on ⋯ itself
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(api.playSpotify).not.toHaveBeenCalled()
  })

  test('Escape with focus elsewhere in the tile closes it too; focus on ⋯', async () => {
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    tile(panel('Recent'), 'Demo Album').focus() // Shift+Tab from Play now
    expect(menu(panel('Recent'), 'Demo Album')).not.toBeNull()
    key(document.activeElement, 'Escape')
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(document.activeElement).toBe(more(panel('Recent'), 'Demo Album'))
  })

  test('focus moving on to another tile closes it; Escape there leaves focus put', async () => {
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    button(menu(panel('Recent'), 'Demo Album'), 'Add to queue').focus()
    more(panel('Recent'), 'Demo Album').focus() // Tab: still in the tile
    expect(menu(panel('Recent'), 'Demo Album')).not.toBeNull()
    tile(panel('Recent'), 'Example Mix').focus() // Tab again: on to the next tile
    flushSync()
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    key(document.activeElement, 'Escape')
    expect(document.activeElement).toBe(tile(panel('Recent'), 'Example Mix'))
  })

  test('a tap outside the tile closes it, and leaves focus to the tap', async () => {
    render()
    await settle()
    const dots = more(panel('Recent'), 'Demo Album')
    click(dots)
    pointerDown(menu(panel('Recent'), 'Demo Album')) // inside, between its buttons: stays open
    document.activeElement.blur() // as such a tap leaves focus nowhere
    flushSync()
    expect(menu(panel('Recent'), 'Demo Album')).not.toBeNull()
    pointerDown(document.body) // blank space, or the start of a scroll
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(dots.getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).not.toBe(dots)

    click(dots)
    pointerDown(tile(panel('Recent'), 'Example Mix'))
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(api.playSpotify).not.toHaveBeenCalled() // a tap ends in a click; this one didn't
  })

  test('a tap on the ⋯ of another tile opens that menu instead', async () => {
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    pointerDown(more(panel('Recent'), 'Example Mix'))
    click(more(panel('Recent'), 'Example Mix'))
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(menu(panel('Recent'), 'Example Mix')).not.toBeNull()
  })

  test('another sub-tab closes it: it is closed on coming back', async () => {
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    await open('Lists')
    await open('Recent')
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(more(panel('Recent'), 'Demo Album').getAttribute('aria-expanded')).toBe('false')
  })

  test('once closed, it listens for no more taps or keys', async () => {
    render()
    await settle()
    const listening = vi.spyOn(document, 'addEventListener')
    const done = vi.spyOn(document, 'removeEventListener')
    click(more(panel('Recent'), 'Demo Album'))
    pointerDown(document.body)
    const added = listening.mock.calls.map(([type, fn]) => [type, fn])
    const removed = done.mock.calls.map(([type, fn]) => [type, fn])
    expect(added.length).toBeGreaterThan(0)
    expect(removed).toEqual(expect.arrayContaining(added))
    vi.restoreAllMocks()
  })

  test('one menu at a time', async () => {
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    click(more(panel('Recent'), 'Example Mix'))
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()
    expect(menu(panel('Recent'), 'Example Mix')).not.toBeNull()
  })

  test('the same item in two lists has a menu of its own in each', async () => {
    render()
    await open('Lists')
    click(more(panel('Lists'), 'Example Mix'))
    expect(menu(panel('Lists'), 'Example Mix')).not.toBeNull()
    expect(menu(panel('Recent'), 'Example Mix')).toBeNull()
  })

  test('while a tile is being queued it ignores taps; another tile can be queued', async () => {
    const first = deferred()
    api.playSpotify.mockReturnValueOnce(first.promise)
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    click(button(menu(panel('Recent'), 'Demo Album'), 'Add to queue'))
    expect(tile(panel('Recent'), 'Demo Album').getAttribute('aria-busy')).toBe('true')
    click(tile(panel('Recent'), 'Demo Album'))
    click(more(panel('Recent'), 'Demo Album'))
    expect(menu(panel('Recent'), 'Demo Album')).toBeNull()

    click(more(panel('Recent'), 'Example Mix'))
    click(button(menu(panel('Recent'), 'Example Mix'), 'Add to queue'))
    expect(api.playSpotify.mock.calls).toEqual([
      ['LR', ALBUM, 'end'],
      ['LR', MIX, 'end'],
    ])
    first.resolve(null)
    await settle()
    expect(tile(panel('Recent'), 'Demo Album').getAttribute('aria-busy')).toBe('false')
  })

  test('a queueing that fails says why', async () => {
    api.playSpotify.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Living Room'))
    render()
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    click(button(menu(panel('Recent'), 'Demo Album'), 'Play next'))
    await settle()
    expect(toast()).toBe("Living Room isn't responding")
  })

  test('a queueing that ends after the page is gone is still said, by the room it went to', async () => {
    const add = deferred()
    api.playSpotify.mockReturnValue(add.promise)
    render({ coord: 'PAT', room: 'Patio' })
    await settle()
    click(more(panel('Recent'), 'Demo Album'))
    click(button(menu(panel('Recent'), 'Demo Album'), 'Play next'))
    leave()
    add.resolve(null)
    await settle()
    expect(toast()).toBe("Added to Patio's queue")
    expect(location.hash).toBe('#/pick/LR')
  })
})

describe('signed out of Spotify', () => {
  const settingsLink = () =>
    [...target.querySelectorAll('a')].find((a) => a.getAttribute('href') === '#/settings')

  test('not connected: a pointer to Settings in place of the lists, not an error', async () => {
    api.getSpotifyList.mockRejectedValue(new ApiError(409, 'spotify_not_connected'))
    render()
    await settle()
    expect(text()).toContain("Spotify isn't connected. Connect it in Settings")
    expect(settingsLink()).toBeDefined()
    expect(target.querySelector('[role=tablist]')).toBeNull()
    expect(button(target, 'Try again')).toBeUndefined()
    expect(toast()).toBe('')
  })

  test('not set up: says so, with a link to Settings', async () => {
    api.getSpotifyList.mockRejectedValue(new ApiError(409, 'spotify_not_configured'))
    render()
    await settle()
    expect(text()).toContain("Spotify isn't set up on the hub.")
    expect(settingsLink()).toBeDefined()
    expect(target.querySelector('[role=tablist]')).toBeNull()
  })

  test('a play refused for want of a sign-in: said, and the pointer replaces the lists', async () => {
    api.playSpotify.mockRejectedValue(new ApiError(409, 'spotify_not_connected'))
    render()
    await settle()
    click(tile(panel('Recent'), 'Liked Songs'))
    await settle()
    expect(toast()).toBe("Spotify isn't connected: connect it in Settings")
    expect(settingsLink()).toBeDefined()
    expect(target.querySelector('[role=tablist]')).toBeNull()
    expect(location.hash).toBe('#/pick/LR')
  })

  test('a list refused by Spotify for another reason is an error, with Try again', async () => {
    api.getSpotifyList.mockRejectedValueOnce(new ApiError(409, 'spotify_forbidden'))
    render()
    await settle()
    expect(text(panel('Recent'))).toContain("Spotify refused the hub: check the app owner's")
    expect(button(panel('Recent'), 'Try again')).toBeDefined()
  })
})

describe('search', () => {
  // The search box is the display's form field.
  const box = () => screen.entry()
  const sections = () =>
    [...panel('Search').querySelectorAll('h2')].map((h) => [
      h.textContent.trim(),
      titles(h.parentElement),
    ])

  /** Type `value` into the box, as each keystroke would leave it. */
  const type = (value) => screen.type(value)

  async function wait(ms) {
    await vi.advanceTimersByTimeAsync(ms)
    flushSync()
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })

  test('a labelled search box in the display, read only once Search is opened', async () => {
    render()
    expect(box()).toBe(null)
    await open('Search')
    expect(display.form).toMatchObject({ title: 'SEARCH SPOTIFY', kind: 'search', maxLength: 100 })
    expect(box().getAttribute('aria-label')).toBe('SEARCH SPOTIFY')
    expect(box().type).toBe('search')
    expect(box().getAttribute('maxlength')).toBe('100')
    expect(document.activeElement).toBe(box())
    expect(api.searchSpotify).not.toHaveBeenCalled()
  })

  test('asks 300 ms after the last keystroke, once', async () => {
    render()
    await open('Search')
    type('de')
    await wait(200)
    type('dem')
    await wait(299)
    expect(api.searchSpotify).not.toHaveBeenCalled()
    await wait(1)
    expect(api.searchSpotify).toHaveBeenCalledExactlyOnceWith('dem')
  })

  test('fewer than 2 characters, spaces aside: no search, and a hint', async () => {
    render()
    await open('Search')
    type(' d ')
    await wait(1000)
    expect(api.searchSpotify).not.toHaveBeenCalled()
    expect(text(panel('Search'))).toContain('Type at least 2 characters.')
    type('  de  ')
    await wait(300)
    expect(api.searchSpotify).toHaveBeenCalledExactlyOnceWith('de')
  })

  test('results in sections: Songs, Albums, Playlists; an empty one is left out', async () => {
    api.searchSpotify.mockResolvedValue({ tracks: [SONG], albums: [], playlists: [MIX, MORNING] })
    render()
    await open('Search')
    type('demo')
    await wait(300)
    await settle()
    expect(sections()).toEqual([
      ['Songs', ['Demo Song 1']],
      ['Playlists', ['Example Mix', 'Morning Demo']],
    ])
  })

  test('nothing found: says so', async () => {
    render()
    await open('Search')
    type('zzz')
    await wait(300)
    await settle()
    expect(text(panel('Search'))).toContain('Nothing found for “zzz”.')
  })

  test('Searching… from the first keystroke, while it waits to ask', async () => {
    render()
    await open('Search')
    type('de')
    expect(text(panel('Search'))).toContain('Searching…')
    await wait(300)
    await settle()
    expect(text(panel('Search'))).not.toContain('Searching…')
    expect(text(panel('Search'))).toContain('Nothing found for “de”.')
    type('d')
    expect(text(panel('Search'))).not.toContain('Searching…')
  })

  test('an item a section repeats shows once', async () => {
    api.searchSpotify.mockResolvedValue({ tracks: [SONG, SONG], albums: [ALBUM], playlists: [] })
    render()
    await open('Search')
    type('demo')
    await wait(300)
    await settle()
    expect(sections()).toEqual([
      ['Songs', ['Demo Song 1']],
      ['Albums', ['Demo Album']],
    ])
  })

  test('Searching… while it asks; the older results stay until the new ones come', async () => {
    const second = deferred()
    api.searchSpotify
      .mockResolvedValueOnce({ tracks: [SONG], albums: [], playlists: [] })
      .mockReturnValueOnce(second.promise)
    render()
    await open('Search')
    type('demo')
    await wait(300)
    await settle()
    type('demo s')
    await wait(300)
    expect(text(panel('Search'))).toContain('Searching…')
    expect(sections()).toEqual([['Songs', ['Demo Song 1']]])
    second.resolve({ tracks: [], albums: [ALBUM], playlists: [] })
    await settle()
    expect(text(panel('Search'))).not.toContain('Searching…')
    expect(sections()).toEqual([['Albums', ['Demo Album']]])
  })

  test('a reply to an older search is ignored, whichever comes first', async () => {
    const older = deferred()
    const newer = deferred()
    api.searchSpotify.mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise)
    render()
    await open('Search')
    type('ex')
    await wait(300)
    type('exa')
    await wait(300)
    newer.resolve({ tracks: [], albums: [], playlists: [MIX] })
    await settle()
    older.resolve({ tracks: [SONG], albums: [], playlists: [] })
    await settle()
    expect(sections()).toEqual([['Playlists', ['Example Mix']]])

    const late = deferred()
    api.searchSpotify.mockReturnValueOnce(late.promise)
    type('exam')
    await wait(300)
    type('e') // too short: whatever 'exam' finds is no longer wanted
    late.resolve({ tracks: [SONG], albums: [], playlists: [] })
    await settle()
    expect(sections()).toEqual([])
    expect(text(panel('Search'))).not.toContain('Searching…')
  })

  test('Enter searches at once', async () => {
    render()
    await open('Search')
    type('demo')
    screen.enter()
    await settle()
    expect(api.searchSpotify).toHaveBeenCalledExactlyOnceWith('demo')
    await wait(300)
    expect(api.searchSpotify).toHaveBeenCalledOnce()
  })

  test('a search that fails says why; Try again searches again', async () => {
    api.searchSpotify.mockRejectedValueOnce(new ApiError(503, 'spotify_busy'))
    api.searchSpotify.mockResolvedValueOnce({ tracks: [], albums: [ALBUM], playlists: [] })
    render()
    await open('Search')
    type('demo')
    await wait(300)
    await settle()
    expect(text(panel('Search'))).toContain("Spotify isn't answering just now")
    click(button(panel('Search'), 'Try again'))
    await settle()
    expect(api.searchSpotify).toHaveBeenLastCalledWith('demo')
    expect(sections()).toEqual([['Albums', ['Demo Album']]])
  })

  test('a search refused for want of a sign-in: the pointer to Settings', async () => {
    api.searchSpotify.mockRejectedValue(new ApiError(409, 'spotify_not_connected'))
    render()
    await open('Search')
    type('demo')
    await wait(300)
    await settle()
    expect(text()).toContain("Spotify isn't connected.")
    expect(target.querySelector('[role=tablist]')).toBeNull()
  })

  test('a result plays like any tile, and has a ⋯ menu', async () => {
    api.searchSpotify.mockResolvedValue({ tracks: [SONG], albums: [ALBUM], playlists: [] })
    render()
    await open('Search')
    type('demo')
    await wait(300)
    await settle()
    click(more(panel('Search'), 'Demo Song 1'))
    click(button(menu(panel('Search'), 'Demo Song 1'), 'Play next'))
    await settle()
    expect(api.playSpotify).toHaveBeenLastCalledWith('LR', SONG, 'next')
    click(tile(panel('Search'), 'Demo Album'))
    await settle()
    expect(api.playSpotify).toHaveBeenLastCalledWith('LR', ALBUM, 'replace')
    expect(location.hash).toBe('#/')
  })

  test('a search still waiting when the page goes asks nothing', async () => {
    render()
    await open('Search')
    type('demo')
    leave()
    await wait(1000)
    expect(api.searchSpotify).not.toHaveBeenCalled()
  })
})
