/**
 * This device's own preferences (Settings › Display), kept in its localStorage, so the TV and a
 * phone may differ: CONTRAST BOOST (cover art with more contrast, on unless turned off) and ICON
 * KEYS (symbols instead of words on the keys, off unless turned on). Storage that throws (private
 * mode) gives each its default, and a change then holds until the page reloads.
 */

/** Where this device remembers its contrast boost: 'on' or 'off'. */
export const BOOST_KEY = 'sh1400.contrastBoost'
/** Where this device remembers its icon keys: 'on' or 'off'. */
export const ICON_KEY = 'sh1400.iconKeys'

/** What this device chose under `key`, or `fallback`: none, one it doesn't know, no storage. */
function stored(key, fallback) {
  try {
    const value = localStorage.getItem(key)
    return value === 'on' ? true : value === 'off' ? false : fallback
  } catch {
    return fallback
  }
}

function remember(key, on) {
  try {
    localStorage.setItem(key, on ? 'on' : 'off')
  } catch {
    // private mode or storage full: it holds until the page reloads
  }
}

let contrastBoost = $state(stored(BOOST_KEY, true))
let iconKeys = $state(stored(ICON_KEY, false))

export const prefs = {
  /**
   * Whether cover art gets the contrast boost (art.js artLevels: a gamma before dithering, so it
   * stands out more).
   */
  get contrastBoost() {
    return contrastBoost
  },
  /** Turn the contrast boost on or off, remembered on this device. */
  setContrastBoost(on) {
    contrastBoost = Boolean(on)
    remember(BOOST_KEY, contrastBoost)
  },

  /** Whether action and mode keys show a symbol instead of their words (Key's `icon`). */
  get iconKeys() {
    return iconKeys
  },
  /** Turn icon keys on or off, remembered on this device. Every key follows at once. */
  setIconKeys(on) {
    iconKeys = Boolean(on)
    remember(ICON_KEY, iconKeys)
  },

  /** The defaults again, storage untouched (between tests). */
  reset() {
    contrastBoost = true
    iconKeys = false
  },
}
