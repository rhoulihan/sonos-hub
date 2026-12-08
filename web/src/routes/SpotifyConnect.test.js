import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { mountDisplay } from '../../test/display.js'
import { deferred } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { display } from '../lib/display.svelte.js'
import { humanDate } from '../lib/format.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import SpotifyConnect from './SpotifyConnect.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getSpotifyStatus: vi.fn(),
  spotifyLogin: vi.fn(),
  spotifyComplete: vi.fn(),
  spotifyLogout: vi.fn(),
}))

/** The local day `n` days from now, as the hub sends it: "2027-06-06". */
function inDays(n) {
  const day = new Date()
  day.setDate(day.getDate() + n)
  const pad = (v) => String(v).padStart(2, '0')
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`
}

const connected = (days = 150) => ({
  configured: true,
  connected: true,
  display_name: 'Demo User',
  expires_on: inDays(days),
})
const SIGNED_OUT = { configured: true, connected: false, display_name: null, expires_on: null }
const NOT_SET_UP = { configured: false, connected: false, display_name: null, expires_on: null }
const CONSENT = 'https://accounts.spotify.com/authorize?client_id=example&state=one'
const SECRET = 'AQDexamplesecretcode0123456789'
const PASTED = `http://127.0.0.1:8888/callback?code=${SECRET}&state=one`
const STALE =
  'That address is from an earlier sign-in, or more than 10 minutes old. Choose Connect to start again.'

let target
let component
let screen // the display: the paste box is its form

async function render() {
  component = mount(SpotifyConnect, { target })
  await settle()
}

/** Let pending requests resolve and the card redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const text = () => target.textContent.replace(/\s+/g, ' ')
const button = (label) =>
  [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === label)
const link = () => target.querySelector('a')
const box = () => screen.entry() // the display's form field
const save = () => screen.key('Save') // the display's SAVE
const cancel = () => screen.key('Cancel') // the display's CANCEL
const toast = () => appToast.text // the display shows it

function click(element) {
  element.click()
  flushSync()
}

function type(input, value) {
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

/** Connect, then paste `value` into the display's form and choose SAVE. */
async function pasteAndFinish(value) {
  if (!box()) {
    click(button(text().includes('Reconnect') ? 'Reconnect' : 'Connect'))
    await settle()
  }
  box().focus() // as a tap to paste does
  type(box(), value)
  click(save())
  await settle()
}

/** Leave the page, as navigating away does. */
function leave() {
  unmount(component)
  component = null
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  display.reset()
  screen = mountDisplay()
  api.getSpotifyStatus.mockReset().mockResolvedValue(connected())
  api.spotifyLogin.mockReset().mockResolvedValue({ url: CONSENT })
  api.spotifyComplete.mockReset().mockResolvedValue({ display_name: 'Demo User' })
  api.spotifyLogout.mockReset().mockResolvedValue(null)
})

afterEach(() => {
  if (component) unmount(component)
  target.remove()
  screen.destroy()
  display.reset()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('status', () => {
  test('connected: as whom and the day to reconnect by; Reconnect and Disconnect', async () => {
    await render()
    expect(text()).toContain(`Connected as Demo User · reconnect by ${humanDate(inDays(150))}`)
    expect(text()).toContain('If Spotify stopped working, reconnect.')
    expect(text()).not.toContain('Reconnect soon')
    expect(button('Reconnect').querySelector('.led.on')).toBeNull() // no need to stand out
    expect(button('Disconnect')).toBeDefined()
    expect(button('Connect')).toBeUndefined()
    expect(box()).toBeNull()
  })

  test('a sign-in that ends within 14 days: Reconnect soon, and Reconnect stands out', async () => {
    api.getSpotifyStatus.mockResolvedValue(connected(14))
    await render()
    expect(text()).toContain('Reconnect soon')
    expect(button('Reconnect').querySelector('.led.on')).not.toBeNull() // its LED lit
  })

  test('not connected: Connect, and nothing to disconnect', async () => {
    api.getSpotifyStatus.mockResolvedValue(SIGNED_OUT)
    await render()
    expect(text()).toContain('Not connected')
    expect(button('Connect').querySelector('.led.on')).not.toBeNull()
    expect(button('Disconnect')).toBeUndefined()
    expect(text()).not.toContain('If Spotify stopped working')
  })

  test('not set up: says what to add, with nothing to press', async () => {
    api.getSpotifyStatus.mockResolvedValue(NOT_SET_UP)
    await render()
    expect(text()).toContain("Not set up: add SONOS_HUB_SPOTIFY_CLIENT_ID to the hub's .env")
    expect(target.querySelectorAll('button').length).toBe(0)
  })

  test('a status that cannot be read: why, and Try again reads it again', async () => {
    api.getSpotifyStatus.mockRejectedValueOnce(new ApiError(0, 'network'))
    await render()
    expect(text()).toContain("Can't reach the hub")
    click(button('Try again'))
    await settle()
    expect(api.getSpotifyStatus).toHaveBeenCalledTimes(2)
    expect(text()).toContain('Connected as Demo User')
  })
})

describe('connect', () => {
  test('Connect: the steps, a link that opens Spotify in a new tab, and the paste box in the display', async () => {
    const login = deferred()
    api.spotifyLogin.mockReturnValue(login.promise)
    api.getSpotifyStatus.mockResolvedValue(SIGNED_OUT)
    await render()
    click(button('Connect'))
    expect(button('Connect').getAttribute('aria-disabled')).toBe('true')
    click(button('Connect'))
    expect(api.spotifyLogin).toHaveBeenCalledOnce()

    login.resolve({ url: CONSENT })
    await settle()
    expect(button('Connect').getAttribute('aria-disabled')).toBe('false')
    // A link the user follows, not window.open() after an await: popup blockers allow it.
    expect(link().getAttribute('href')).toBe(CONSENT)
    expect(link().getAttribute('target')).toBe('_blank')
    expect(link().getAttribute('rel')).toBe('noopener noreferrer')
    expect(link().textContent.trim()).toBe('Open Spotify')
    expect(document.activeElement).toBe(link())
    const steps = [...target.querySelectorAll('ol > li')].map((li) =>
      li.textContent.replace(/\s+/g, ' ').trim(),
    )
    expect(steps).toEqual([
      'Choose Open Spotify, then approve access in the Spotify tab. Open Spotify',
      "Your browser then shows an error page at 127.0.0.1 — that's expected.",
      "Copy the whole address from that page's address bar, paste it into the display and " +
        'choose Save.',
    ])
    expect(display.form).toMatchObject({ title: 'PASTE ADDRESS', kind: 'url' })
    expect(box().getAttribute('aria-label')).toBe('PASTE ADDRESS')
    expect(box().getAttribute('autocapitalize')).toBe('off')
    expect(box().value).toBe('')
    expect(box().getAttribute('aria-invalid')).toBe(null)
  })

  test('Finish: sends the paste, says who is connected, closes the steps, empties the box', async () => {
    api.getSpotifyStatus.mockResolvedValue(SIGNED_OUT)
    await render()
    api.getSpotifyStatus.mockResolvedValue(connected())
    await pasteAndFinish(`  ${PASTED}\n`)
    expect(api.spotifyComplete).toHaveBeenCalledExactlyOnceWith(PASTED)
    expect(toast()).toBe('Connected as Demo User')
    expect(box()).toBeNull()
    expect(link()).toBeNull()
    expect(api.getSpotifyStatus).toHaveBeenCalledTimes(2)
    expect(text()).toContain('Connected as Demo User · reconnect by')
    expect(document.activeElement).toBe(button('Reconnect'))

    click(button('Reconnect')) // a later sign-in starts with an empty box
    await settle()
    expect(box().value).toBe('')
  })

  test('Finish twice quickly sends the paste once: the form is busy meanwhile', async () => {
    const completing = deferred()
    api.spotifyComplete.mockReturnValue(completing.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    expect(text()).toContain('Connecting…')
    expect(display.busy).toBe(true)
    expect(save().getAttribute('aria-disabled')).toBe('true')
    click(save())
    screen.enter()
    completing.resolve({ display_name: 'Demo User' })
    await settle()
    expect(api.spotifyComplete).toHaveBeenCalledOnce()
  })

  test('a stale paste: its message in the form, which stays open with the paste and focus', async () => {
    api.spotifyComplete.mockRejectedValueOnce(new ApiError(422, 'spotify_login', null, null, STALE))
    await render()
    await pasteAndFinish(PASTED)
    expect(box().getAttribute('aria-invalid')).toBe('true')
    expect(toast()).toBe(STALE) // in the form's title line (Display.svelte)
    expect(appToast.kind).toBe('error')
    expect(document.activeElement).toBe(box())
    expect(box().value).toBe(PASTED) // kept, to fix
    expect(text()).not.toContain('Connecting…')
    expect(display.busy).toBe(false) // settled: SAVE again

    await pasteAndFinish(PASTED)
    expect(api.spotifyComplete).toHaveBeenCalledTimes(2)
    expect(box()).toBeNull()
  })

  test('any other failure is shown in the form too', async () => {
    api.spotifyComplete.mockRejectedValueOnce(new ApiError(0, 'network'))
    await render()
    await pasteAndFinish(PASTED)
    expect(toast()).toBe("Can't reach the hub")
    expect(box().getAttribute('aria-invalid')).toBe('true')
  })

  test('CANCEL after a refusal: its message goes with the steps', async () => {
    api.spotifyComplete.mockRejectedValueOnce(new ApiError(422, 'spotify_login', null, null, STALE))
    await render()
    await pasteAndFinish(PASTED)
    expect(toast()).toBe(STALE)
    click(cancel())
    expect(toast()).toBe('')
    expect(document.activeElement).toBe(button('Reconnect'))
  })

  test("the refusal is the form's own: it marks the field, and says it again when repeated", async () => {
    const refuse = vi.spyOn(display, 'refuse')
    api.spotifyComplete.mockRejectedValue(new ApiError(422, 'spotify_login', null, null, STALE))
    await render()
    await pasteAndFinish(PASTED)
    expect(refuse).toHaveBeenCalledOnce()
    const first = appToast.message
    click(save()) // the same paste, refused again for the same reason
    await settle()
    expect(appToast.message).not.toBe(first)
    expect(toast()).toBe(STALE)
    expect(box().getAttribute('aria-invalid')).toBe('true')
  })

  test('another form opened over PASTE ADDRESS closes the steps; their reply is dropped', async () => {
    const completing = deferred()
    api.spotifyComplete.mockReturnValue(completing.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    const close = display.openForm({ title: 'RENAME DEN' }) // e.g. Rooms › Rename, on Settings
    flushSync()
    expect(link()).toBeNull()
    expect(text()).not.toContain('Connecting…')
    completing.reject(new ApiError(422, 'spotify_login', null, null, STALE))
    await settle()
    expect(toast()).toBe('')
    expect(display.form.title).toBe('RENAME DEN') // left alone
    close()
    flushSync()
    click(button('Reconnect')) // a new sign-in works as ever
    await settle()
    expect(display.form.title).toBe('PASTE ADDRESS')
    expect(link()).not.toBeNull()
  })

  test('Enter in the box saves it, as SAVE does', async () => {
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    screen.enter()
    await settle()
    expect(api.spotifyComplete).toHaveBeenCalledExactlyOnceWith(PASTED)
    expect(box()).toBeNull()
  })

  test('the pasted address is never in a toast, the log or a message', async () => {
    const logged = ['log', 'info', 'warn', 'error', 'debug'].map((name) =>
      vi.spyOn(console, name).mockImplementation(() => {}),
    )
    const toasts = []
    const show = vi.spyOn(appToast, 'show')
    api.spotifyComplete
      .mockRejectedValueOnce(new ApiError(422, 'spotify_login', null, null, STALE))
      .mockRejectedValueOnce(new ApiError(0, 'network'))
      .mockRejectedValueOnce(new TypeError('a bug'))
    await render()
    const pages = [] // the card's and the display's markup after each try: none may hold it
    for (let i = 0; i < 4; i += 1) {
      await pasteAndFinish(PASTED)
      toasts.push(toast())
      pages.push(target.innerHTML, screen.html())
    }
    expect(box()).toBeNull() // the fourth went through
    const said = [...toasts, ...show.mock.calls.flat(), ...logged.flatMap((s) => s.mock.calls)]
    expect(said.map(String).filter((s) => s.includes(SECRET))).toEqual([])
    expect(pages.filter((html) => html.includes(SECRET))).toEqual([])
    expect(text()).not.toContain(SECRET)
  })

  test('a refused paste that ends after the page is gone is toasted, never the paste', async () => {
    const show = vi.spyOn(appToast, 'show')
    const completing = deferred()
    api.spotifyComplete.mockReturnValue(completing.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    leave()
    completing.reject(new ApiError(422, 'spotify_login', null, null, STALE))
    await settle()
    expect(toast()).toBe(STALE)
    expect(show.mock.calls.flat().filter((s) => String(s).includes(SECRET))).toEqual([])
  })

  test('a refusal for a sign-in that was dropped leaves the newer one alone', async () => {
    const first = deferred()
    api.spotifyComplete.mockReturnValueOnce(first.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    click(cancel())
    api.spotifyLogin.mockResolvedValue({ url: `${CONSENT}-two` })
    click(button('Reconnect'))
    await settle()
    expect(document.activeElement).toBe(link())

    first.reject(new ApiError(422, 'spotify_login', null, null, STALE))
    await settle()
    expect(box().getAttribute('aria-invalid')).toBe(null)
    expect(toast()).toBe('')
    expect(document.activeElement).toBe(link()) // not taken by the box

    // The newer sign-in isn't held up by the older one's request.
    expect(text()).not.toContain('Connecting…')
    await pasteAndFinish(PASTED)
    expect(api.spotifyComplete).toHaveBeenCalledTimes(2)
    expect(box()).toBeNull()
  })

  test('the newer sign-in can finish while a dropped one is still waiting', async () => {
    const first = deferred()
    api.spotifyComplete.mockReturnValueOnce(first.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    click(cancel())
    click(button('Reconnect'))
    await settle()
    expect(text()).not.toContain('Connecting…')
    await pasteAndFinish(PASTED)
    expect(api.spotifyComplete).toHaveBeenCalledTimes(2)
    expect(box()).toBeNull()
    first.reject(new ApiError(422, 'spotify_login', null, null, STALE))
    await settle()
    expect(toast()).not.toBe(STALE)
  })

  test("a dropped sign-in's reply leaves the newer Finish busy", async () => {
    const first = deferred()
    const second = deferred()
    api.spotifyComplete.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    click(cancel())
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    first.reject(new ApiError(0, 'network'))
    await settle()
    expect(text()).toContain('Connecting…')
    click(save())
    expect(api.spotifyComplete).toHaveBeenCalledTimes(2)
    second.resolve({ display_name: 'Demo User' })
    await settle()
    expect(box()).toBeNull()
  })

  test('a sign-in that was dropped but went through: said, and the status re-read', async () => {
    const first = deferred()
    api.spotifyComplete.mockReturnValueOnce(first.promise)
    api.getSpotifyStatus.mockResolvedValue(SIGNED_OUT)
    await render()
    click(button('Connect'))
    await settle()
    type(box(), PASTED)
    click(save())
    click(cancel())
    click(button('Connect'))
    await settle()
    type(box(), 'half a paste')

    api.getSpotifyStatus.mockResolvedValue(connected())
    first.resolve({ display_name: 'Demo User' })
    await settle()
    expect(toast()).toBe('Connected as Demo User') // it's true: the hub is signed in
    expect(text()).toContain('Connected as Demo User · reconnect by')
    expect(box().value).toBe('half a paste') // the newer steps are the user's to close
    expect(document.activeElement).toBe(link()) // not moved to Reconnect
  })

  test('CANCEL closes the steps and empties the box; focus goes back to the button', async () => {
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(cancel())
    expect(box()).toBeNull()
    expect(document.activeElement).toBe(button('Reconnect'))
    click(button('Reconnect'))
    await settle()
    expect(box().value).toBe('')
  })

  test('CANCEL while SAVE runs, then a refusal: the steps stay closed', async () => {
    const completing = deferred()
    api.spotifyComplete.mockReturnValue(completing.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    click(cancel())
    completing.reject(new ApiError(422, 'spotify_login', null, null, STALE))
    await settle()
    expect(box()).toBeNull()
    expect(toast()).toBe('')
    expect(link()).toBeNull()
    expect(document.activeElement).toBe(button('Reconnect'))
  })

  test('Connect again while the steps are open: a new sign-in, an empty box, no problem', async () => {
    api.spotifyComplete.mockRejectedValueOnce(new ApiError(422, 'spotify_login', null, null, STALE))
    await render()
    await pasteAndFinish(PASTED)
    api.spotifyLogin.mockResolvedValue({ url: `${CONSENT}-two` })
    click(button('Reconnect'))
    await settle()
    expect(api.spotifyLogin).toHaveBeenCalledTimes(2)
    expect(link().getAttribute('href')).toBe(`${CONSENT}-two`)
    expect(box().value).toBe('')
    expect(box().getAttribute('aria-invalid')).toBe(null)
    expect(toast()).not.toBe(STALE) // the older sign-in's problem went with it
  })

  test('a Connect that fails: a toast says why, and no steps', async () => {
    api.spotifyLogin.mockRejectedValue(new ApiError(409, 'spotify_not_configured'))
    await render()
    click(button('Reconnect'))
    await settle()
    expect(toast()).toBe("Spotify isn't set up on the hub")
    expect(box()).toBeNull()
    expect(button('Reconnect').getAttribute('aria-disabled')).toBe('false')
  })

  test('a SAVE that ends after the page is gone: still toasted, nothing focused', async () => {
    const completing = deferred()
    api.spotifyComplete.mockReturnValue(completing.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    leave()
    expect(box()).toBeNull() // the form went with the page
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    completing.resolve({ display_name: 'Demo User' })
    await settle()
    expect(toast()).toBe('Connected as Demo User')
    expect(api.getSpotifyStatus).toHaveBeenCalledOnce()
    expect(focus).not.toHaveBeenCalled()
  })

  test('a refused paste that ends after the page is gone focuses nothing', async () => {
    const completing = deferred()
    api.spotifyComplete.mockReturnValue(completing.promise)
    await render()
    click(button('Reconnect'))
    await settle()
    type(box(), PASTED)
    click(save())
    leave()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    completing.reject(new ApiError(0, 'network'))
    await settle()
    expect(focus).not.toHaveBeenCalled()
    expect(toast()).toBe("Can't reach the hub") // no field to show it on
  })

  test('a Connect that ends after the page is gone focuses nothing, and opens no form', async () => {
    const login = deferred()
    api.spotifyLogin.mockReturnValue(login.promise)
    await render()
    click(button('Reconnect'))
    leave()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    login.resolve({ url: CONSENT })
    await settle()
    expect(focus).not.toHaveBeenCalled()
    expect(display.form).toBe(null)
  })
})

describe('disconnect', () => {
  test('asks first, in the page; Cancel keeps the sign-in', async () => {
    const confirm = vi.spyOn(window, 'confirm')
    await render()
    click(button('Disconnect'))
    expect(confirm).not.toHaveBeenCalled()
    expect(text()).toContain('Disconnect Spotify?')
    click(button('Cancel'))
    await settle()
    expect(api.spotifyLogout).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(button('Disconnect'))
  })

  test('once confirmed, the hub forgets the sign-in and Connect takes focus', async () => {
    await render()
    click(button('Disconnect'))
    api.getSpotifyStatus.mockResolvedValue(SIGNED_OUT)
    click(button('Disconnect'))
    await settle()
    expect(api.spotifyLogout).toHaveBeenCalledOnce()
    expect(toast()).toBe('Disconnected from Spotify')
    expect(text()).toContain('Not connected')
    expect(document.activeElement).toBe(button('Connect'))
  })

  test('a Disconnect that fails: a toast says why', async () => {
    api.spotifyLogout.mockRejectedValue(new ApiError(0, 'network'))
    await render()
    click(button('Disconnect'))
    click(button('Disconnect'))
    await settle()
    expect(toast()).toBe("Can't reach the hub")
    expect(text()).toContain('Connected as Demo User')
  })
})
