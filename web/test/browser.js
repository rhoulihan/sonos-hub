/**
 * Stand-ins for the browser that opened the app, for INSTALL (lib/install.svelte.js): its user
 * agent, whether the page is a secure context, whether it is open as an installed app, and the
 * install offer (beforeinstallprompt) a Chromium browser makes.
 */

import { vi } from 'vitest'

export const UA = {
  chromeWindows:
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) ' +
    'Chrome/131.0.0.0 Safari/537.36',
  edgeWindows:
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) ' +
    'Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0',
  chromeAndroid:
    'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) ' +
    'Chrome/131.0.0.0 Mobile Safari/537.36',
  chromeMac:
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) ' +
    'Chrome/131.0.0.0 Safari/537.36',
  safariIphone:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like ' +
    'Gecko) Version/18.1 Mobile/15E148 Safari/604.1',
  chromeIphone:
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like ' +
    'Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1',
  // An iPad asks for the desktop site: it says it is a Mac, but has a touch screen.
  safariMac:
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) ' +
    'Version/18.1 Safari/605.1.15',
  firefoxWindows:
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0',
  firefoxMac:
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:133.0) Gecko/20100101 Firefox/133.0',
}

/**
 * A window as install.start() reads it: an EventTarget with `isSecureContext`, a `navigator`
 * (`userAgent`, `maxTouchPoints`, iOS's `standalone`) and `matchMedia` for display-mode.
 */
export function browser({
  ua = UA.chromeWindows,
  secure = true,
  standalone = false,
  touch = 0,
  iosStandalone = undefined,
} = {}) {
  const win = new EventTarget()
  win.isSecureContext = secure
  win.navigator = { userAgent: ua, maxTouchPoints: touch, standalone: iosStandalone }
  win.matchMedia = (query) => ({ matches: standalone && query === '(display-mode: standalone)' })
  return win
}

/**
 * The offer a Chromium browser makes when the app can be installed: a beforeinstallprompt event
 * whose prompt() shows the browser's dialog, and whose userChoice settles with the outcome, once
 * `choose('accepted' | 'dismissed')` is called.
 */
export function offer() {
  const event = new Event('beforeinstallprompt', { cancelable: true })
  let choose
  event.userChoice = new Promise((resolve) => {
    choose = (outcome) => resolve({ outcome, platform: 'web' })
  })
  event.prompt = vi.fn(async () => {})
  event.choose = (outcome) => choose(outcome)
  return event
}
