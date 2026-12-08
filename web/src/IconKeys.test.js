import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { home } from '../test/home.js'
import App from './App.svelte'
import { ICONS } from './kit/icons.js'
import { controls } from './lib/controls.svelte.js'
import { display } from './lib/display.svelte.js'
import { focus } from './lib/focus.svelte.js'
import { prefs } from './lib/prefs.svelte.js'
import { toast } from './lib/toast.svelte.js'

// ICON KEYS on: every action and mode key on every page shows its symbol, the display's key row
// among them; keys whose legend is data keep their words. The whole app, on the placeholder home,
// with the hub's replies played by the test.

/** Legends that are data, not actions: they keep their words with ICON KEYS on. */
const DATA_KEYS = new Set([
  ...['Living Room', 'Den', 'Kitchen', 'Patio'], // rooms
  ...['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], // an alarm's days
  ...['Every day', 'Weekdays', 'Weekends'], // days, chosen at once
])
/** Minutes: the sleep timer's lengths ('15 min'), and its time left on SLEEP while it runs. */
const MINUTES = /^\d+ min$/
const isData = (words) => DATA_KEYS.has(words) || MINUTES.test(words)

const item = (kind, n, title) => ({
  uri: `spotify:${kind}:${n}`,
  kind,
  title,
  subtitle: 'Demo User',
  art_url: null,
})
const MIX = item('playlist', 1, 'Example Mix')
const LINE_IN = {
  name: 'Audio Component',
  level: 4,
  autoplay_room_uuid: null,
  autoplay_volume: null,
  autoplay_include_linked: false,
  autoplay_stored_volume: 40,
}
const ALARM = {
  id: 1,
  room_uuid: 'LR',
  start: '07:00',
  days: ['MO', 'TU', 'WE', 'TH', 'FR'],
  enabled: true,
  volume: 20,
  include_linked: false,
  source: { kind: 'chime', id: null, title: null },
  duration: null,
}

// What the hub answers, by method and path; anything else, an empty reply.
let replies
const REPLIES = () => ({
  'GET /api/favorites': [{ id: 'FV:2/1', title: 'Example Mix', art_url: null }],
  'GET /api/stations': [{ id: 1, name: 'Example FM', url: 'http://example.com/s', logo_url: null }],
  'GET /api/groups/LR/queue': [
    { index: 0, title: 'Clair de lune', artist: 'Claude Debussy', art_url: null, duration_s: 300 },
    { index: 1, title: 'Gymnopédie 1', artist: 'Erik Satie', art_url: null, duration_s: 195 },
  ],
  'GET /api/spotify/status': {
    configured: true,
    connected: true,
    display_name: 'Demo User',
    expires_on: '2027-06-01',
  },
  'GET /api/spotify/recent': { items: [MIX], next_offset: null },
  'GET /api/spotify/playlists': { items: [MIX], next_offset: 1 },
  'GET /api/spotify/albums': { items: [], next_offset: null },
  'GET /api/spotify/liked': { items: [], next_offset: null },
  'POST /api/spotify/login': { url: 'https://accounts.example.com/authorize' },
  'GET /api/alarms': { alarms: [ALARM], unreadable: 0 },
  'GET /api/settings': { tempo_lookup: true },
  'GET /api/health': { status: 'ok', version: '0.1.0' },
  'GET /api/rooms/LR/settings': {
    bass: 0,
    treble: 0,
    loudness: true,
    balance: 0,
    status_light: true,
    buttons_locked: false,
    line_in: LINE_IN,
  },
})

class FakeSocket {
  constructor() {
    sockets.push(this)
  }
  close() {}
}
let sockets
let target
let component

/** The placeholder home: Living Room's group playing, its sleep timer set; Den a stereo pair. */
const HOME = () =>
  home({
    rooms: { DEN: { stereo_pair: true } },
    living: {
      transport: 'PLAYING',
      sleep_remaining_s: 600,
      track: { title: 'Morning Jazz', artist: 'Example Artist', uri: 'x-sonos:1' },
    },
  })

async function render(hash) {
  location.hash = hash
  component = mount(App, { target })
  flushSync()
  sockets[0].onopen?.()
  sockets[0].onmessage({ data: JSON.stringify({ type: 'state', now: 1000, state: HOME() }) })
  await settle()
}

/** Let pending requests resolve and the page redraw. */
async function settle() {
  for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const text = (element) => element.textContent.replace(/\s+/g, ' ').trim()
const keys = (root = target) => [...root.querySelectorAll('button.key, a.key')]
/**
 * A key's accessible name: its aria-label, else its text, leaving out what is hidden from all (the
 * hidden attribute) or from screen readers (aria-hidden). An icon key's words are only visually
 * hidden: they name it, from its first render.
 */
function nameOf(k) {
  if (k.hasAttribute('aria-label')) return k.getAttribute('aria-label')
  const spoken = k.cloneNode(true)
  for (const gone of spoken.querySelectorAll('[hidden], [aria-hidden="true"]')) gone.remove()
  return text(spoken)
}

/** Each tab panel is named by its tab: by the tab's words, symbol or not. */
function panelNames() {
  return [...target.querySelectorAll('[role="tabpanel"]')].map((panel) =>
    nameOf(document.getElementById(panel.getAttribute('aria-labelledby'))),
  )
}

/** A key by its name. */
const key = (name, root = target) => keys(root).find((k) => nameOf(k) === name)

async function press(name) {
  const found = key(name)
  expect(found, name).toBeTruthy()
  found.click()
  await settle()
}

/** The keys that show words though they are no data: their names. None, with ICON KEYS on. */
function wordy() {
  return keys()
    .filter((k) => {
      const legend = k.querySelector('.legend')
      if (legend.querySelector('svg')) return false
      const words = text(legend)
      return /[A-Za-z]/.test(words) && !isData(words) // '⋯' is no words
    })
    .map(nameOf)
}

/** Each key has a name to say, from its first render. */
function nameless() {
  return keys().filter((k) => !nameOf(k))
}

/** The display's key row: each key's name and the symbol it shows ('' for words). */
function displayRow() {
  return keys(target.querySelector('.display .keys')).map((k) => [
    nameOf(k),
    k.querySelector('.legend svg') ? symbol(k) : '',
  ])
}

/** The ICONS name a key's symbol is drawn from. */
function symbol(k) {
  const ds = [...k.querySelectorAll('.legend svg path')].map((p) => p.getAttribute('d'))
  return Object.keys(ICONS).find((name) => ICONS[name].join('|') === ds.join('|')) ?? '?'
}

/** Every key on show has a symbol, unless its legend is data, and a name to say. */
function allSymbols() {
  expect(wordy()).toEqual([])
  expect(nameless()).toEqual([])
}

beforeEach(() => {
  sockets = []
  replies = REPLIES()
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('requestAnimationFrame', () => 1)
  vi.stubGlobal('cancelAnimationFrame', () => {})
  // No slides: the room controls open at once.
  vi.stubGlobal('matchMedia', (query) => ({
    matches: query === '(prefers-reduced-motion: reduce)',
    addEventListener() {},
    removeEventListener() {},
  }))
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (path, init) => {
      const at = `${init?.method ?? 'GET'} ${path.split('?')[0]}`
      const reply = at in replies ? replies[at] : null
      if (reply instanceof Response) return reply
      return new Response(reply === null ? '' : JSON.stringify(reply), {
        headers: { 'Content-Type': 'application/json' },
      })
    }),
  )
  localStorage.clear()
  focus.reset()
  display.reset()
  controls.reset()
  toast.clear()
  prefs.reset()
  prefs.setIconKeys(true)
  target = document.createElement('div')
  document.body.append(target)
})

afterEach(() => {
  if (component) unmount(component)
  component = null
  target.remove()
  location.hash = ''
  focus.reset()
  display.reset()
  controls.reset()
  prefs.reset()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("the owner's ask: every key under the display shows a symbol", () => {
  test('ROOMS, MUSIC, QUEUE and SETUP, DISP and TAP', async () => {
    await render('#/')
    expect(displayRow()).toEqual([
      ['Rooms', 'rooms'],
      ['Music', 'music'],
      ['Queue', 'queue'],
      ['Setup', 'setup'],
      ['Display mode', 'display'],
      ['Tap tempo', 'tempo'],
    ])
    for (const k of keys(target.querySelector('.display .keys'))) {
      expect(text(k.querySelector('.legend'))).toBe('') // no words on show
      expect(k.title).not.toBe('')
    }
  })

  test('CANCEL and SAVE in a form', async () => {
    await render('#/settings')
    await press('Rename Patio')
    expect(display.form.title).toBe('RENAME PATIO')
    expect(displayRow().slice(4)).toEqual([
      ['Cancel', 'close'],
      ['Save', 'check'],
    ])
  })

  test('CANCEL and ENTER in a search', async () => {
    await render('#/pick/LR')
    await press('Spotify')
    await press('Search')
    expect(display.form.kind).toBe('search')
    expect(displayRow().slice(4)).toEqual([
      ['Cancel', 'close'],
      ['Enter', 'enter'],
    ])
  })

  test('off again: the words are back, no reload', async () => {
    await render('#/')
    prefs.setIconKeys(false)
    flushSync()
    expect(displayRow()).toEqual([
      ['Rooms', ''],
      ['Music', ''],
      ['Queue', ''],
      ['Setup', ''],
      ['Display mode', ''],
      ['Tap tempo', ''],
    ])
    for (const k of keys(target.querySelector('.display .keys'))) {
      expect(k.hasAttribute('aria-labelledby')).toBe(false) // named by the words on its face
    }
    expect(keys(target.querySelector('.display .keys')).map((k) => text(k))).toEqual([
      'Rooms',
      'Music',
      'Queue',
      'Setup',
      'Disp',
      'Tap',
    ])
  })
})

describe('every page: each action and mode key a symbol, data keys their words', () => {
  test('Rooms: the strips, a sleep timer choosing, the room controls with autoplay open', async () => {
    await render('#/')
    allSymbols()
    // Living Room's: its timer runs (its time left shows), so its lengths offer Turn off too.
    const living = [...target.querySelectorAll('article')].find((a) =>
      text(a.querySelector('h2')).includes('Living Room'),
    )
    key('Sleep timer, 10 min left', living).click()
    flushSync()
    expect(key('Turn off timer', living)).toBeTruthy()
    key('Room controls for Living Room + Den + Kitchen', living).click()
    await settle()
    await press('Autoplay')
    expect(target.querySelector('select')).not.toBeNull()
    allSymbols()
    // The data keys: a room picker and the sleep timer's lengths and time left keep their words.
    for (const name of ['Living Room', 'Den', 'Kitchen', '15 min', '10 min']) {
      expect(
        keys().some((k) => text(k.querySelector('.legend')) === name),
        name,
      ).toBe(true)
    }
  })

  test('Music: the sources, and Spotify with a ⋯ menu open and LOAD MORE', async () => {
    await render('#/pick/LR')
    allSymbols()
    await press('Spotify')
    // Its panels named by their tabs, as with words.
    expect(panelNames().sort()).toEqual(
      ['Albums', 'Faves', 'Liked', 'Lists', 'Radio', 'Recent', 'Search', 'Spotify'].sort(),
    )
    await press('Lists')
    expect(key('Load more')).toBeTruthy()
    // The first ⋯ key in the list on show (Lists), not in a hidden one.
    const more = [...target.querySelectorAll('[aria-label^="More options for"]')].find(
      (k) => !k.closest('[hidden]'),
    )
    more.click()
    await settle()
    expect(key('Play next')).toBeTruthy()
    allSymbols()
  })

  test('Queue: CLEAR and EDIT, editing, and the question CLEAR asks', async () => {
    await render('#/queue/LR')
    allSymbols()
    await press('Edit queue')
    expect(key('Move Clair de lune down')).toBeTruthy()
    await press('Clear queue')
    expect(key('Cancel')).toBeTruthy()
    allSymbols()
  })

  test('Settings: speakers, rooms, alarms, Spotify, stations, and their forms', async () => {
    replies['GET /api/settings'] = new Response('', { status: 503 }) // TRY AGAIN, too
    await render('#/settings')
    expect(key('Try again')).toBeTruthy()
    expect(key('Separate Den')).toBeTruthy()
    allSymbols()
    await press('Pair Patio') // its panel: CLOSE and PAIR
    expect(key('Close')).toBeTruthy()
    allSymbols()
    await press('Close')
    await press('Add alarm') // its form: the days, ADD and CANCEL
    expect(key('Mon')).toBeTruthy()
    allSymbols()
    await press('Cancel')
    await press('Edit Example FM') // SAVE and CANCEL
    expect(key('Save')).toBeTruthy()
    allSymbols()
    await press('Reconnect') // OPEN SPOTIFY, and the display's paste form
    expect(key('Open Spotify')).toBeTruthy()
    allSymbols()
  })

  test('a group that is gone: BACK TO ROOMS', async () => {
    await render('#/queue/GONE')
    expect(key('Back to Rooms')).toBeTruthy()
    allSymbols()
  })
})
