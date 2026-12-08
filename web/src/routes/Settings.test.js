import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { browser, offer, UA } from '../../test/browser.js'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { display } from '../lib/display.svelte.js'
import { install } from '../lib/install.svelte.js'
import { BOOST_KEY, ICON_KEY, prefs } from '../lib/prefs.svelte.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import { ICONS } from '../kit/icons.js'
import Settings from './Settings.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  discover: vi.fn(),
  getStations: vi.fn(),
  addStation: vi.fn(),
  updateStation: vi.fn(),
  deleteStation: vi.fn(),
  getSpotifyStatus: vi.fn(),
  getAlarms: vi.fn(),
  getSettings: vi.fn(),
  patchSettings: vi.fn(),
  getHealth: vi.fn(),
}))

const speaker = (name, model, ip) => ({ uuid: `RINCON_${name}`, name, model, ip })
const EXAMPLE = {
  id: 1,
  name: 'Example FM',
  url: 'http://example.com/stream',
  logo_url: 'http://example.com/logo.png',
}
const TEST = { id: 2, name: 'Test FM', url: 'http://example.com/s', logo_url: null }

let target
let component

async function render() {
  component = mount(Settings, { target, props: { live: fakeLive(home()) } })
  await settle()
}

/** Let pending requests resolve and the page redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const button = (text) =>
  [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === text)
const labelled = (label) => target.querySelector(`[aria-label="${label}"]`)
const field = (label) => {
  const tag = [...target.querySelectorAll('label')].find((l) => l.textContent.trim() === label)
  return target.querySelector(`#${tag.htmlFor}`)
}
const stations = () => [...target.querySelectorAll('[aria-labelledby="stations-heading"] > li')]
const text = (element) => element.textContent.replace(/\s+/g, ' ').trim()
/** The section headed `name`. */
const section = (name) =>
  [...target.querySelectorAll('section > h2')].find((h) => text(h) === name).closest('section')
/** The Display section's switch whose printed name is `name`, or null. */
const switchNamed = (name) =>
  [...section('Display').querySelectorAll('[role="switch"]')].find(
    (s) => text(s.querySelector('.name')) === name,
  ) ?? null
const tempo = () => switchNamed('Tempo lookup')
const boost = () => switchNamed('Contrast boost')
const icons = () => switchNamed('Icon keys')
const toast = () => appToast.text // App.svelte shows it

function click(element) {
  element.click()
  flushSync()
}

function type(input, value) {
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  localStorage.clear()
  display.reset()
  prefs.reset()
  install.reset()
  api.discover.mockReset()
  api.getStations.mockReset().mockResolvedValue([EXAMPLE, TEST])
  api.addStation.mockReset().mockImplementation(async (s) => ({ id: 3, ...s }))
  api.updateStation.mockReset().mockImplementation(async (id, s) => ({ id, ...s }))
  api.deleteStation.mockReset().mockResolvedValue(null)
  api.getAlarms.mockReset().mockResolvedValue({ alarms: [], unreadable: 0 }) // see Alarms.test.js
  api.getSettings.mockReset().mockResolvedValue({ tempo_lookup: true, secure_url: null })
  api.patchSettings.mockReset().mockResolvedValue(null)
  api.getHealth.mockReset().mockResolvedValue({ status: 'ok', version: '0.1.0' })
  api.getSpotifyStatus.mockReset().mockResolvedValue({
    configured: true,
    connected: false,
    display_name: null,
    expires_on: null,
  })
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
  prefs.reset()
  install.reset()
  vi.restoreAllMocks()
})

test('its sections, Alarms among them, read from the speakers', async () => {
  await render()
  const headings = [...target.querySelectorAll('section > h2')].map((h) => h.textContent.trim())
  expect(headings).toEqual([
    'Speakers',
    'Rooms',
    'Alarms',
    'Spotify',
    'Radio stations',
    'Display',
    'About',
  ])
  expect(api.getAlarms).toHaveBeenCalledOnce()
})

test("Rooms offers Rename and Pair, not Settings…: a room's settings are on its strip", async () => {
  await render()
  const rooms = section('Rooms')
  const keys = new Set([...rooms.querySelectorAll('button')].map((b) => b.textContent.trim()))
  expect(keys).toEqual(new Set(['Rename', 'Pair…']))
  expect(button('Settings…')).toBeUndefined()
  expect(target.querySelector('dialog')).toBeNull()
})

test("a rack of its own, labelled, with no badge (the display's is the one)", async () => {
  await render()
  expect(target.querySelector('.rack .label').textContent).toBe('Setup')
  expect(target.querySelector('.badge')).toBeNull()
  expect(text(target.querySelector('h1'))).toBe('Settings')
})

describe('the display: TEMPO LOOKUP', () => {
  test('reads the hub setting; a flip is sent, the switch busy until answered', async () => {
    const reply = deferred()
    api.patchSettings.mockReturnValue(reply.promise)
    await render()
    expect(api.getSettings).toHaveBeenCalledOnce()
    expect(tempo().getAttribute('aria-checked')).toBe('true')
    expect(text(tempo().querySelector('.name'))).toBe('Tempo lookup')
    const note = target.querySelector(`#${tempo().getAttribute('aria-describedby')}`)
    expect(text(note)).toBe('Sends title and artist to Deezer')
    click(tempo())
    expect(api.patchSettings).toHaveBeenCalledWith({ tempo_lookup: false })
    expect(tempo().getAttribute('aria-checked')).toBe('false')
    expect(tempo().disabled).toBe(true)
    reply.resolve(null)
    await settle()
    expect(tempo().disabled).toBe(false)
    expect(tempo().getAttribute('aria-checked')).toBe('false')
    click(tempo())
    await settle()
    expect(api.patchSettings).toHaveBeenLastCalledWith({ tempo_lookup: true })
  })

  test('off on the hub: off here', async () => {
    api.getSettings.mockResolvedValue({ tempo_lookup: false })
    await render()
    expect(tempo().getAttribute('aria-checked')).toBe('false')
  })

  test('a change the hub refuses: back as it was, and the display says why', async () => {
    api.patchSettings.mockRejectedValue(new ApiError(0, 'network'))
    await render()
    click(tempo())
    await settle()
    expect(tempo().getAttribute('aria-checked')).toBe('true')
    expect(toast()).toBe("Can't reach the hub")
  })

  test('a read that fails: why, and Try again', async () => {
    api.getSettings.mockRejectedValueOnce(new ApiError(0, 'network'))
    await render()
    expect(tempo()).toBeNull()
    expect(text(section('Display'))).toContain("Can't reach the hub")
    click(button('Try again'))
    await settle()
    expect(tempo().getAttribute('aria-checked')).toBe('true')
  })
})

describe('the display: CONTRAST BOOST, per device', () => {
  test('a switch, on by default, with what it does', async () => {
    await render()
    expect(boost().getAttribute('aria-checked')).toBe('true')
    const note = target.querySelector(`#${boost().getAttribute('aria-describedby')}`)
    expect(text(note)).toBe('Sharper cover art on this screen')
  })

  test('a flip changes this screen at once, remembered here; the hub is not asked', async () => {
    await render()
    click(boost())
    expect(boost().getAttribute('aria-checked')).toBe('false')
    expect(prefs.contrastBoost).toBe(false)
    expect(localStorage.getItem(BOOST_KEY)).toBe('off')
    click(boost())
    expect(prefs.contrastBoost).toBe(true)
    expect(localStorage.getItem(BOOST_KEY)).toBe('on')
    expect(api.patchSettings).not.toHaveBeenCalled()
  })

  test('off on this device: off here', async () => {
    prefs.setContrastBoost(false)
    await render()
    expect(boost().getAttribute('aria-checked')).toBe('false')
  })

  test("there even while the hub's settings can't be read", async () => {
    api.getSettings.mockRejectedValueOnce(new ApiError(0, 'network'))
    await render()
    expect(tempo()).toBeNull()
    expect(boost()).not.toBeNull()
  })
})

describe('the keys: ICON KEYS, per device', () => {
  test('a switch beside CONTRAST BOOST, off by default, with what it does', async () => {
    await render()
    expect(icons().getAttribute('aria-checked')).toBe('false')
    const note = target.querySelector(`#${icons().getAttribute('aria-describedby')}`)
    expect(text(note)).toBe('Symbols instead of words on the keys')
    expect(icons().closest('section')).toBe(boost().closest('section'))
  })

  test('a flip changes every key at once, remembered here; the hub is not asked', async () => {
    await render()
    const discover = () =>
      [...target.querySelectorAll('button')].find((b) => text(b) === 'Discover speakers')
    expect(discover().querySelector('svg')).toBeNull()
    click(icons())
    expect(icons().getAttribute('aria-checked')).toBe('true')
    expect(prefs.iconKeys).toBe(true)
    expect(localStorage.getItem(ICON_KEY)).toBe('on')
    expect(discover().querySelector('.legend svg')).not.toBeNull() // no reload
    click(icons())
    expect(prefs.iconKeys).toBe(false)
    expect(localStorage.getItem(ICON_KEY)).toBe('off')
    expect(discover().querySelector('svg')).toBeNull()
    expect(api.patchSettings).not.toHaveBeenCalled()
  })

  test('on on this device: on here', async () => {
    prefs.setIconKeys(true)
    await render()
    expect(icons().getAttribute('aria-checked')).toBe('true')
  })

  test("there even while the hub's settings can't be read", async () => {
    api.getSettings.mockRejectedValueOnce(new ApiError(0, 'network'))
    await render()
    expect(icons()).not.toBeNull()
  })
})

describe('INSTALL, per device: the app without the browser around it', () => {
  const SECURE = 'https://sonos.home.example.com'
  /** The Display section's INSTALL key (a button, or a link to the secure address). */
  const key = () =>
    [...section('Display').querySelectorAll('button.key, a.key')].find((k) =>
      /^Install(ed)?$/.test(text(k)),
    ) ?? null
  const note = () => text(target.querySelector(`#${key().getAttribute('aria-describedby')}`))
  /** Open Settings in `win`, the hub's secure address `secureUrl`. */
  async function open(win, secureUrl = SECURE) {
    api.getSettings.mockResolvedValue({ tempo_lookup: true, secure_url: secureUrl })
    install.start(win)
    await render()
  }

  test('offered by the browser: INSTALL prompts; accepted, it reads INSTALLED, off', async () => {
    const win = browser({ ua: UA.chromeWindows })
    await open(win)
    const event = offer()
    win.dispatchEvent(event)
    flushSync()
    expect(key().tagName).toBe('BUTTON')
    expect(text(key())).toBe('Install')
    expect(key().disabled).toBe(false)
    expect(note()).toBe('Opens as an app, no browser bars')
    expect(key().closest('section')).toBe(boost().closest('section'))

    click(key())
    expect(event.prompt).toHaveBeenCalledOnce()
    expect(key().getAttribute('aria-disabled')).toBe('true') // the browser's dialog is up
    event.choose('accepted')
    await settle()
    expect(text(key())).toBe('Installed')
    expect(key().disabled).toBe(true)
    expect(note()).toBe('Installed on this device')
  })

  test('dismissed: off until the browser offers again; then INSTALL prompts again', async () => {
    const win = browser({ ua: UA.edgeWindows })
    await open(win)
    const first = offer()
    win.dispatchEvent(first)
    flushSync()
    click(key())
    first.choose('dismissed')
    await settle()
    expect(text(key())).toBe('Install')
    expect(key().disabled).toBe(true)
    expect(note()).toBe('Install from the browser menu')
    const second = offer()
    win.dispatchEvent(second)
    flushSync()
    expect(key().disabled).toBe(false)
    click(key())
    expect(second.prompt).toHaveBeenCalledOnce()
  })

  test('open as an installed app: INSTALLED, off', async () => {
    await open(browser({ standalone: true }))
    expect(text(key())).toBe('Installed')
    expect(key().disabled).toBe(true)
    expect(note()).toBe('Installed on this device')
  })

  test('iPhone and iPad: Share, then Add to Home Screen', async () => {
    await open(browser({ ua: UA.safariIphone, touch: 5 }))
    expect(key().disabled).toBe(true)
    expect(note()).toBe('Tap Share, then Add to Home Screen')
  })

  test('Safari on a Mac: File › Add to Dock', async () => {
    await open(browser({ ua: UA.safariMac }))
    expect(key().disabled).toBe(true)
    expect(note()).toBe('File › Add to Dock')
  })

  test('any other browser, which offers nothing: Chrome or Edge', async () => {
    await open(browser({ ua: UA.firefoxWindows }))
    expect(key().disabled).toBe(true)
    expect(note()).toBe('Open in Chrome or Edge to install')
  })

  test('plain http: INSTALL opens the secure address, at Settings', async () => {
    await open(browser({ ua: UA.chromeAndroid, secure: false }))
    expect(key().tagName).toBe('A')
    expect(key().getAttribute('href')).toBe(`${SECURE}/#/settings`)
    expect(text(key())).toBe('Install')
    expect(note()).toBe('Installing uses the secure address')
  })

  test('plain http, and the hub has no secure address: off, and why', async () => {
    await open(browser({ ua: UA.chromeAndroid, secure: false }), null)
    expect(key().tagName).toBe('BUTTON')
    expect(key().disabled).toBe(true)
    expect(note()).toBe('Installing needs an https address')
  })

  test("there even while the hub's settings can't be read", async () => {
    api.getSettings.mockRejectedValueOnce(new ApiError(0, 'network'))
    install.start(browser({ secure: false }))
    await render()
    expect(tempo()).toBeNull()
    expect(note()).toBe('Installing needs an https address')
  })

  test('ICON KEYS: a download symbol; INSTALLED, a check', async () => {
    prefs.setIconKeys(true)
    const win = browser()
    await open(win)
    const event = offer()
    win.dispatchEvent(event)
    flushSync()
    const symbol = () =>
      [...key().querySelectorAll('.legend svg path')].map((p) => p.getAttribute('d'))
    expect(symbol()).toEqual(ICONS.install)
    expect(key().title).toBe('Install')
    click(key())
    event.choose('accepted')
    await settle()
    expect(symbol()).toEqual(ICONS.check)
  })
})

describe('about', () => {
  test("the hub's name and version", async () => {
    await render()
    expect(text(section('About'))).toContain('Sonos Hub 0.1.0')
  })

  test('a version that cannot be read is left out', async () => {
    api.getHealth.mockRejectedValue(new ApiError(0, 'network'))
    await render()
    expect(text(section('About'))).toContain('Sonos Hub')
    expect(text(section('About'))).not.toContain('0.1.0')
    expect(toast()).toBe('')
  })
})

describe('discover', () => {
  test('busy until the hub answers, then how many it found: name, model and IP', async () => {
    const reply = deferred()
    api.discover.mockReturnValue(reply.promise)
    await render()
    click(button('Discover speakers'))
    expect(api.discover).toHaveBeenCalledOnce()
    // aria-disabled, not disabled: a focused button that turns disabled loses focus.
    expect(button('Discover speakers').getAttribute('aria-disabled')).toBe('true')
    click(button('Discover speakers'))
    expect(api.discover).toHaveBeenCalledOnce()
    const lamp = () => button('Discover speakers').querySelector('.led')
    expect(lamp().classList.contains('on')).toBe(true) // its LED lit while it looks
    expect(target.textContent).toContain('Looking for speakers')

    reply.resolve({
      found: [
        speaker('Patio', 'Connect:Amp', '192.168.1.24'),
        speaker('Den', 'Play:3', '192.168.1.22'),
      ],
    })
    await settle()
    expect(button('Discover speakers').getAttribute('aria-disabled')).toBe('false')
    expect(lamp().classList.contains('on')).toBe(false)
    expect(target.textContent).toContain('Found 2 speakers')
    const found = [...target.querySelectorAll('[aria-label="Speakers found"] > li')]
    expect(found.map((li) => li.textContent.replace(/\s+/g, ' ').trim())).toEqual([
      'Den Play:3 · 192.168.1.22',
      'Patio Connect:Amp · 192.168.1.24',
    ])
  })

  test('one speaker is "1 speaker"', async () => {
    api.discover.mockResolvedValue({ found: [speaker('Den', 'Play:3', '192.168.1.22')] })
    await render()
    click(button('Discover speakers'))
    await settle()
    expect(target.textContent).toContain('Found 1 speaker')
    expect(target.textContent).not.toContain('Found 1 speakers')
  })

  test('none: says so, with a hint', async () => {
    api.discover.mockResolvedValue({ found: [] })
    await render()
    click(button('Discover speakers'))
    await settle()
    expect(target.textContent).toContain('Found 0 speakers')
    expect(target.querySelector('[aria-label="Speakers found"]')).toBeNull()
  })

  test('a Discover that fails after the page is gone is still toasted', async () => {
    const reply = deferred()
    api.discover.mockReturnValue(reply.promise)
    await render()
    click(button('Discover speakers'))
    leave()
    reply.reject(new ApiError(409, 'discover_in_progress'))
    await settle()
    expect(toast()).toBe('Discovery is already running')
  })

  test('one already running: a toast says so', async () => {
    api.discover.mockRejectedValue(new ApiError(409, 'discover_in_progress'))
    await render()
    click(button('Discover speakers'))
    await settle()
    expect(toast()).toBe('Discovery is already running')
    expect(button('Discover speakers').getAttribute('aria-disabled')).toBe('false')
  })
})

test('a Rooms section lists the rooms to rename (RoomNames.test.js has the rest)', async () => {
  await render()
  const heading = [...target.querySelectorAll('h2')].find((h) => h.textContent.trim() === 'Rooms')
  const section = heading.closest('section')
  expect(section.querySelectorAll('li').length).toBe(4)
  expect(labelled('Rename Living Room')).not.toBeNull()
})

test('a Spotify section shows the sign-in (SpotifyConnect.test.js has the rest)', async () => {
  await render()
  const heading = [...target.querySelectorAll('h2')].find((h) => h.textContent.trim() === 'Spotify')
  expect(heading.closest('section').textContent).toContain('Not connected')
  expect(api.getSpotifyStatus).toHaveBeenCalledOnce()
})

describe('stations', () => {
  test('listed with their URL and logo, or a placeholder', async () => {
    await render()
    const [example, test] = stations()
    expect(example.textContent).toContain('Example FM')
    expect(example.textContent).toContain('http://example.com/stream')
    expect(example.querySelector('img').getAttribute('src')).toBe('http://example.com/logo.png')
    expect(test.querySelector('img')).toBeNull()
  })

  test('none yet: says so', async () => {
    api.getStations.mockResolvedValue([])
    await render()
    expect(target.textContent).toContain('No radio stations yet')
  })

  test('add: trimmed, an empty logo URL is null, then the list is read again', async () => {
    await render()
    type(field('Name'), '  New FM ')
    type(field('Stream URL'), ' http://example.com/new ')
    type(field('Logo URL (optional)'), '   ')
    click(button('Add station'))
    await settle()
    expect(api.addStation).toHaveBeenCalledWith({
      name: 'New FM',
      url: 'http://example.com/new',
      logo_url: null,
    })
    expect(api.getStations).toHaveBeenCalledTimes(2)
    expect(field('Name').value).toBe('') // ready for the next one
    expect(toast()).toBe('Added New FM')
  })

  test('add: a logo URL is sent as given', async () => {
    await render()
    type(field('Name'), 'New FM')
    type(field('Stream URL'), 'http://example.com/new')
    type(field('Logo URL (optional)'), 'https://example.com/new.png')
    click(button('Add station'))
    await settle()
    expect(api.addStation).toHaveBeenCalledWith({
      name: 'New FM',
      url: 'http://example.com/new',
      logo_url: 'https://example.com/new.png',
    })
  })

  test('edit fills the form; Save updates that station', async () => {
    await render()
    click(labelled('Edit Example FM'))
    await settle()
    expect(target.textContent).toContain('Edit Example FM')
    expect(field('Name').value).toBe('Example FM')
    expect(field('Stream URL').value).toBe('http://example.com/stream')
    expect(field('Logo URL (optional)').value).toBe('http://example.com/logo.png')
    expect(document.activeElement).toBe(field('Name'))

    type(field('Name'), 'Example FM 2')
    type(field('Logo URL (optional)'), '')
    click(button('Save'))
    await settle()
    expect(api.updateStation).toHaveBeenCalledWith(1, {
      name: 'Example FM 2',
      url: 'http://example.com/stream',
      logo_url: null,
    })
    expect(api.addStation).not.toHaveBeenCalled()
    expect(button('Add station')).toBeDefined() // back to adding
    expect(toast()).toBe('Saved Example FM 2')
  })

  test('Cancel stops editing and empties the form', async () => {
    await render()
    click(labelled('Edit Test FM'))
    await settle()
    click(button('Cancel'))
    expect(field('Name').value).toBe('')
    expect(button('Add station')).toBeDefined()
    expect(button('Save')).toBeUndefined()
  })

  test('a field the hub refuses (422) is marked, says what it wants, and takes focus', async () => {
    api.addStation.mockRejectedValueOnce(
      new ApiError(422, 'http_error', null, [
        { type: 'value_error', loc: ['body', 'url'], msg: 'Value error, bad' },
      ]),
    )
    await render()
    type(field('Name'), 'Bad FM')
    type(field('Stream URL'), 'ftp://example.com/s')
    click(button('Add station'))
    await settle()
    const url = field('Stream URL')
    expect(url.getAttribute('aria-invalid')).toBe('true')
    expect(field('Name').getAttribute('aria-invalid')).toBe('false')
    const problem = target.querySelector(`#${url.getAttribute('aria-describedby')}`)
    expect(problem.textContent).toBe('Enter a URL that starts with http:// or https://')
    expect(document.activeElement).toBe(url)
    expect(url.value).toBe('ftp://example.com/s') // kept, to fix

    type(url, 'http://example.com/s')
    click(button('Add station'))
    await settle()
    expect(api.addStation).toHaveBeenCalledTimes(2)
    expect(target.textContent).not.toContain('Enter a URL that starts')
  })

  test('a missing name is marked on the name', async () => {
    api.addStation.mockRejectedValueOnce(
      new ApiError(422, 'http_error', null, [{ type: 'string_too_short', loc: ['body', 'name'] }]),
    )
    await render()
    click(button('Add station'))
    await settle()
    expect(field('Name').getAttribute('aria-invalid')).toBe('true')
    expect(target.textContent).toContain('Enter a name')
    expect(document.activeElement).toBe(field('Name'))
  })

  test('a save that fails otherwise: a toast, and the form keeps what was typed', async () => {
    api.addStation.mockRejectedValue(new ApiError(0, 'network'))
    await render()
    type(field('Name'), 'New FM')
    click(button('Add station'))
    await settle()
    expect(toast()).toBe("Can't reach the hub")
    expect(field('Name').value).toBe('New FM')
  })

  test('delete asks first, in the page; Cancel keeps the station', async () => {
    const confirm = vi.spyOn(window, 'confirm')
    await render()
    click(labelled('Delete Example FM'))
    expect(confirm).not.toHaveBeenCalled()
    expect(stations()[0].textContent).toContain('Delete Example FM?')
    click(button('Cancel'))
    await settle()
    expect(api.deleteStation).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(labelled('Delete Example FM'))
  })

  test('delete, once confirmed, removes the station and reads the list again', async () => {
    await render()
    click(labelled('Delete Example FM'))
    api.getStations.mockResolvedValue([TEST])
    click(button('Delete'))
    await settle()
    expect(api.deleteStation).toHaveBeenCalledWith(1)
    expect(stations().length).toBe(1)
    expect(toast()).toBe('Deleted Example FM')
    expect(document.activeElement).toBe(target.querySelector('#stations-heading'))
  })

  test('a delete that ends after the page is gone: nothing is read or focused', async () => {
    const removal = deferred()
    api.deleteStation.mockReturnValue(removal.promise)
    await render()
    click(labelled('Delete Example FM'))
    click(button('Delete'))
    leave()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    removal.resolve(null)
    await settle()
    expect(api.getStations).toHaveBeenCalledOnce()
    expect(focus).not.toHaveBeenCalled()
  })

  test('a refused save that ends after the page is gone focuses nothing', async () => {
    const saving = deferred()
    api.addStation.mockReturnValue(saving.promise)
    await render()
    click(button('Add station'))
    leave()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    saving.reject(new ApiError(422, 'http_error', null, [{ loc: ['body', 'name'] }]))
    await settle()
    expect(focus).not.toHaveBeenCalled()
  })

  test('deleting the station being edited stops the edit', async () => {
    await render()
    click(labelled('Edit Example FM'))
    await settle()
    click(labelled('Delete Example FM'))
    click(button('Delete'))
    await settle()
    expect(button('Add station')).toBeDefined()
    expect(field('Name').value).toBe('')
  })
})
