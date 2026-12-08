/**
 * Installing the app (Settings › Display › INSTALL): a shortcut that opens the hub without the
 * browser around it. What the browser offers decides what INSTALL does, `install.state(secureUrl)`:
 *
 * - 'installed': open as an installed app, or just installed. INSTALLED, off.
 * - 'link': the page came over plain http and the hub has a secure address (its `secure_url`):
 *   INSTALL opens that, as browsers install only from a secure page.
 * - 'insecure': plain http, and the hub has no secure address.
 * - 'prompt': the browser offered to install the app (beforeinstallprompt): INSTALL asks it to.
 * - 'ios': an iPhone or iPad, in any browser: Share, then Add to Home Screen.
 * - 'mac-safari': Safari on a Mac: File › Add to Dock.
 * - 'menu': Chrome or Edge with no offer now (it is installed already, or not offered yet; one
 *   dismissed waits for the next): the browser's own menu.
 * - 'other': any other browser: Chrome or Edge can install it.
 *
 * main.js calls start(window) as the page loads, as the offer may come before Settings is open,
 * and registerWorker(window).
 */

/** What start() reads of the browser: until then, a plain http page in no known browser. */
const UNKNOWN = { secure: false, standalone: false, ios: false, macSafari: false, chromium: false }

let browser = $state(UNKNOWN)
let offer = $state(null) // the browser's beforeinstallprompt, kept until INSTALL uses it
let installed = $state(false)
let busy = $state(false) // the browser's install dialog is up
let listening = null // { win, onOffer, onInstalled } while start() listens

/** What a window says about the browser it is. */
function read(win) {
  const nav = win.navigator
  const ua = nav.userAgent ?? ''
  // iPadOS asks for the desktop site as a Mac; only its touch screen gives it away.
  const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && nav.maxTouchPoints > 1)
  // An installed app opens standalone; iOS says so in navigator.standalone.
  const standalone = Boolean(win.matchMedia?.('(display-mode: standalone)').matches)
  return {
    secure: win.isSecureContext === true,
    standalone: standalone || nav.standalone === true,
    ios,
    // Safari says Version/; Chrome, Edge and Firefox on a Mac don't.
    macSafari: !ios && /Macintosh/.test(ua) && /Version\/[\d.]+ Safari\//.test(ua),
    chromium: !ios && /(Chrome|Chromium|Edg)\//.test(ua),
  }
}

export const install = {
  /** Read the browser, and listen for its offer to install and for the app being installed. */
  start(win) {
    this.reset()
    browser = read(win)
    const onOffer = (event) => {
      event.preventDefault() // no mini-infobar on Android: INSTALL is the way
      offer = event
    }
    const onInstalled = () => {
      installed = true
      offer = null
    }
    win.addEventListener('beforeinstallprompt', onOffer)
    win.addEventListener('appinstalled', onInstalled)
    listening = { win, onOffer, onInstalled }
  },

  /** What INSTALL does here (see above); `secureUrl` is the hub's secure address, or null. */
  state(secureUrl) {
    if (installed || browser.standalone) return 'installed'
    if (!browser.secure) return secureUrl ? 'link' : 'insecure'
    if (offer) return 'prompt'
    if (browser.ios) return 'ios'
    if (browser.macSafari) return 'mac-safari'
    if (browser.chromium) return 'menu'
    return 'other'
  },

  /** Whether the browser's install dialog is up. */
  get busy() {
    return busy
  },

  /** INSTALL in 'prompt': the browser's own dialog; accepted, the app is installed. An offer
   * prompts once: dismissed (or refused), INSTALL waits for the browser's next. */
  async prompt() {
    const asked = offer
    if (!asked || busy) return
    busy = true
    try {
      await asked.prompt()
      const { outcome } = await asked.userChoice
      if (outcome === 'accepted') installed = true
    } catch {
      // the browser wouldn't show it: it offers again when it can
    } finally {
      if (offer === asked) offer = null
      busy = false
    }
  },

  /** As before start(): nothing read, nothing listened to (between tests). */
  reset() {
    if (listening) {
      listening.win.removeEventListener('beforeinstallprompt', listening.onOffer)
      listening.win.removeEventListener('appinstalled', listening.onInstalled)
      listening = null
    }
    browser = UNKNOWN
    offer = null
    installed = false
    busy = false
  },
}

/**
 * Register the service worker (public/sw.js: every request to the network, nothing cached), which
 * some browsers want before they offer to install. Only in a secure context: browsers refuse it
 * over plain http (the TV). Whether it was asked for.
 */
export function registerWorker(win) {
  if (!win.isSecureContext || !win.navigator.serviceWorker) return false
  win.navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {})
  return true
}
