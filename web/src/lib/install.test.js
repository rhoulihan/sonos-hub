import { flushSync } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { browser, offer, UA } from '../../test/browser.js'
import { watch } from '../../test/watch.svelte.js'
import { install, registerWorker } from './install.svelte.js'

const SECURE = 'https://sonos.home.example.com'

beforeEach(() => install.reset())
afterEach(() => {
  install.reset()
  vi.restoreAllMocks()
})

/** What INSTALL does on `win`, given the hub's secure address. */
function stateOn(win, secureUrl = SECURE) {
  install.reset()
  install.start(win)
  return install.state(secureUrl)
}

describe('what INSTALL does, by browser', () => {
  test('nothing read yet (no start): as plain http', () => {
    expect(install.state(SECURE)).toBe('link')
    expect(install.state(null)).toBe('insecure')
  })

  test('open as an installed app: installed, whatever the browser', () => {
    expect(stateOn(browser({ standalone: true }))).toBe('installed')
    expect(stateOn(browser({ ua: UA.safariIphone, touch: 5, iosStandalone: true }))).toBe(
      'installed',
    )
    // An installed app opened over plain http is still one.
    expect(stateOn(browser({ standalone: true, secure: false }))).toBe('installed')
  })

  test('plain http: the secure address, if the hub has one', () => {
    for (const ua of [UA.chromeWindows, UA.safariIphone, UA.firefoxWindows]) {
      expect(stateOn(browser({ ua, secure: false }))).toBe('link')
      expect(stateOn(browser({ ua, secure: false }), null)).toBe('insecure')
    }
  })

  test('iPhone and iPad, in any browser (all Safari underneath): Share, Add to Home Screen', () => {
    expect(stateOn(browser({ ua: UA.safariIphone, touch: 5 }))).toBe('ios')
    expect(stateOn(browser({ ua: UA.chromeIphone, touch: 5 }))).toBe('ios')
    expect(stateOn(browser({ ua: UA.safariMac, touch: 5 }))).toBe('ios') // an iPad
  })

  test('Safari on a Mac: File › Add to Dock', () => {
    expect(stateOn(browser({ ua: UA.safariMac }))).toBe('mac-safari')
  })

  test('Chrome or Edge with no offer: the browser menu', () => {
    for (const ua of [UA.chromeWindows, UA.edgeWindows, UA.chromeAndroid, UA.chromeMac]) {
      expect(stateOn(browser({ ua }))).toBe('menu')
    }
  })

  test('any other browser: Chrome or Edge', () => {
    expect(stateOn(browser({ ua: UA.firefoxWindows }))).toBe('other')
    expect(stateOn(browser({ ua: UA.firefoxMac }))).toBe('other')
  })
})

describe("the browser's offer (beforeinstallprompt)", () => {
  test('kept, its mini-infobar held back: INSTALL then prompts', () => {
    const win = browser()
    install.start(win)
    const event = offer()
    win.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    expect(install.state(SECURE)).toBe('prompt')
    expect(install.state(null)).toBe('prompt')
  })

  test('accepted: installed', async () => {
    const win = browser()
    install.start(win)
    const event = offer()
    win.dispatchEvent(event)
    const done = install.prompt()
    expect(event.prompt).toHaveBeenCalledOnce()
    expect(install.busy).toBe(true)
    install.prompt() // a second press while the dialog is up asks nothing more
    expect(event.prompt).toHaveBeenCalledOnce()
    event.choose('accepted')
    await done
    expect(install.busy).toBe(false)
    expect(install.state(SECURE)).toBe('installed')
  })

  test('dismissed: an offer prompts once, so INSTALL waits for the next', async () => {
    const win = browser()
    install.start(win)
    const first = offer()
    win.dispatchEvent(first)
    const done = install.prompt()
    first.choose('dismissed')
    await done
    expect(install.busy).toBe(false)
    expect(install.state(SECURE)).toBe('menu')
    await install.prompt() // nothing to prompt
    expect(first.prompt).toHaveBeenCalledOnce()
    const second = offer() // Chrome offers again
    win.dispatchEvent(second)
    expect(install.state(SECURE)).toBe('prompt')
  })

  test('a prompt the browser refuses: no error, and INSTALL waits for the next offer', async () => {
    const win = browser()
    install.start(win)
    const event = offer()
    event.prompt.mockRejectedValue(new DOMException('no user gesture', 'NotAllowedError'))
    win.dispatchEvent(event)
    await install.prompt()
    expect(install.busy).toBe(false)
    expect(install.state(SECURE)).toBe('menu')
  })

  test('installed some other way (the browser menu): installed', () => {
    const win = browser()
    install.start(win)
    win.dispatchEvent(offer())
    win.dispatchEvent(new Event('appinstalled'))
    expect(install.state(SECURE)).toBe('installed')
  })

  test('the state is reactive: a page drawing it redraws when the offer comes', () => {
    const win = browser()
    install.start(win)
    const { seen, stop } = watch(() => install.state(SECURE))
    win.dispatchEvent(offer())
    flushSync()
    expect(seen).toEqual(['menu', 'prompt'])
    stop()
  })

  test('reset forgets the window it listened to', () => {
    const win = browser()
    install.start(win)
    install.reset()
    win.dispatchEvent(offer())
    expect(install.state(null)).toBe('insecure')
  })
})

describe('the service worker', () => {
  function worker(secure) {
    const register = vi.fn(async () => ({}))
    const win = browser({ secure })
    win.navigator.serviceWorker = { register }
    return { win, register }
  }

  test('registered in a secure context: /sw.js, for the whole app', () => {
    const { win, register } = worker(true)
    expect(registerWorker(win)).toBe(true)
    expect(register).toHaveBeenCalledWith('/sw.js', { scope: '/' })
  })

  test('not over plain http (the TV): browsers refuse it there', () => {
    const { win, register } = worker(false)
    expect(registerWorker(win)).toBe(false)
    expect(register).not.toHaveBeenCalled()
  })

  test('not where there are none', () => {
    expect(registerWorker(browser({ secure: true }))).toBe(false)
  })

  test('a registration that fails is no error', async () => {
    const { win, register } = worker(true)
    register.mockRejectedValue(new Error('refused'))
    expect(registerWorker(win)).toBe(true)
    await Promise.resolve() // no unhandled rejection
  })
})
