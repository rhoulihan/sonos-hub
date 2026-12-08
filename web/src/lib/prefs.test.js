import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { BOOST_KEY, ICON_KEY, prefs } from './prefs.svelte.js'

beforeEach(() => {
  localStorage.clear()
  prefs.reset()
})

afterEach(() => {
  prefs.reset()
  vi.restoreAllMocks()
})

/** The module loaded afresh, as a page load reads it. */
async function fresh() {
  vi.resetModules()
  return (await import('./prefs.svelte.js')).prefs
}

describe('contrast boost: sharper cover art, per device', () => {
  test('on unless this device turned it off', () => {
    expect(prefs.contrastBoost).toBe(true)
    prefs.setContrastBoost(false)
    expect(prefs.contrastBoost).toBe(false)
    expect(localStorage.getItem(BOOST_KEY)).toBe('off')
    expect(BOOST_KEY).toBe('sh1400.contrastBoost')
    prefs.setContrastBoost(true)
    expect(prefs.contrastBoost).toBe(true)
    expect(localStorage.getItem(BOOST_KEY)).toBe('on')
  })

  test('a fresh start reads what this device chose; anything else is on', async () => {
    for (const [stored, boost] of [
      ['off', false],
      ['on', true],
      [null, true],
      ['maybe', true],
    ]) {
      localStorage.clear()
      if (stored) localStorage.setItem(BOOST_KEY, stored)
      expect((await fresh()).contrastBoost).toBe(boost)
    }
  })

  test('storage that throws (private mode): on, and a change still holds', async () => {
    const get = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    expect((await fresh()).contrastBoost).toBe(true)
    get.mockRestore()
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    prefs.setContrastBoost(false)
    expect(prefs.contrastBoost).toBe(false)
  })

  test('reset turns it back on (between tests)', () => {
    prefs.setContrastBoost(false)
    prefs.reset()
    expect(prefs.contrastBoost).toBe(true)
  })
})

describe('icon keys: symbols instead of words on the keys, per device', () => {
  test('off unless this device turned it on', () => {
    expect(prefs.iconKeys).toBe(false)
    prefs.setIconKeys(true)
    expect(prefs.iconKeys).toBe(true)
    expect(localStorage.getItem(ICON_KEY)).toBe('on')
    expect(ICON_KEY).toBe('sh1400.iconKeys')
    prefs.setIconKeys(false)
    expect(prefs.iconKeys).toBe(false)
    expect(localStorage.getItem(ICON_KEY)).toBe('off')
  })

  test('a fresh start reads what this device chose; anything else is off', async () => {
    for (const [stored, icons] of [
      ['on', true],
      ['off', false],
      [null, false],
      ['maybe', false],
    ]) {
      localStorage.clear()
      if (stored) localStorage.setItem(ICON_KEY, stored)
      expect((await fresh()).iconKeys).toBe(icons)
    }
  })

  test('storage that throws (private mode): off, and a change still holds', async () => {
    const get = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    expect((await fresh()).iconKeys).toBe(false)
    get.mockRestore()
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    prefs.setIconKeys(true)
    expect(prefs.iconKeys).toBe(true)
  })

  test('the two are kept apart', () => {
    prefs.setIconKeys(true)
    expect(prefs.contrastBoost).toBe(true)
    prefs.setContrastBoost(false)
    expect(prefs.iconKeys).toBe(true)
  })

  test('reset turns it back off (between tests)', () => {
    prefs.setIconKeys(true)
    prefs.reset()
    expect(prefs.iconKeys).toBe(false)
  })
})
