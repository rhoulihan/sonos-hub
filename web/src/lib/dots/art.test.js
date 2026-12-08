import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { ART_GAMMA, artLevels, artLuma, artSrc, artUrl, createArtCache } from './art.js'
import { applyGamma, ditherLevels } from './dither.js'
import { ART_DOTS } from './layout.js'

const DOTS = new Float32Array(4096).fill(0.5) // what a load gives the cache: the picture's luma
const settle = () => new Promise((resolve) => setTimeout(resolve, 0))

test('art loads through the hub, which serves it same-origin for the canvas to read', () => {
  expect(artUrl('http://192.168.1.21:1400/getaa?s=1&u=x')).toBe(
    '/api/art?u=http%3A%2F%2F192.168.1.21%3A1400%2Fgetaa%3Fs%3D1%26u%3Dx',
  )
  expect(artUrl('https://i.scdn.co/image/ab67')).toBe(
    '/api/art?u=https%3A%2F%2Fi.scdn.co%2Fimage%2Fab67',
  )
})

test("FAKE mode's covers are the hub's own: loaded as they are", () => {
  expect(artUrl('/api/fake-art/sunrise.png')).toBe('/api/fake-art/sunrise.png')
  expect(artUrl('/api/fake-art/record.png')).toBe('/api/fake-art/record.png')
})

test('any other path, or another host however spelled, goes through /api/art as before', () => {
  for (const url of [
    '/api/state',
    '/cover.png',
    '/api/fake-art/../state',
    '/api/fake-art/sunrise.png?x=1',
    '//example.com/a.png',
    '/\\example.com/a.png',
  ]) {
    expect(artUrl(url)).toBe(`/api/art?u=${encodeURIComponent(url)}`)
  }
})

describe("artSrc: where a list's <img> loads art from", () => {
  const speaker = 'http://192.168.1.21:1400/getaa?s=1&u=x'
  const viaHub = (url) => `/api/art?u=${encodeURIComponent(url)}`

  test('on an https page, http art comes through the hub (the page may not load it itself)', () => {
    expect(artSrc(speaker, 'https:')).toBe(viaHub(speaker))
    expect(artSrc('http://logos.example.com/fm.png', 'https:')).toBe(
      viaHub('http://logos.example.com/fm.png'),
    )
    expect(artSrc('HTTP://logos.example.com/fm.png', 'https:')).toBe(
      viaHub('HTTP://logos.example.com/fm.png'),
    )
  })

  test("on an https page, https art and the hub's own load as they are", () => {
    for (const url of ['https://i.scdn.co/image/ab67', '/api/fake-art/sunrise.png']) {
      expect(artSrc(url, 'https:')).toBe(url)
    }
  })

  test('on an http page (the TV), all art loads as it is', () => {
    for (const url of [speaker, 'https://i.scdn.co/image/ab67', '/api/fake-art/sunrise.png']) {
      expect(artSrc(url, 'http:')).toBe(url)
    }
  })

  test("the page's own protocol by default", () => {
    expect(location.protocol).toBe('http:') // jsdom's page
    expect(artSrc(speaker)).toBe(speaker)
    vi.stubGlobal('location', { protocol: 'https:' })
    try {
      expect(artSrc(speaker)).toBe(viaHub(speaker))
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

describe('artLuma: the middle square, at 64 × 64, stretched in contrast', () => {
  /**
   * A stand-in document whose canvases record drawImage and give a picture (a diagonal ramp, dim:
   * 30–110 of 255) to getImageData.
   */
  function fakeDoc({ context = true } = {}) {
    const draws = []
    const contexts = []
    const doc = {
      createElement: () => {
        const canvas = { width: 0, height: 0 }
        canvas.getContext = () => {
          if (!context) return null
          const ctx = {
            canvas,
            imageSmoothingEnabled: false,
            imageSmoothingQuality: 'low',
            drawImage: vi.fn((...args) => draws.push({ ctx, args })),
            getImageData: vi.fn((x, y, w, h) => {
              const data = new Uint8ClampedArray(w * h * 4)
              for (let i = 0; i < w * h; i++) {
                const v = 30 + Math.round((80 * ((i % w) + Math.floor(i / w))) / (w + h - 2))
                data.set([v, v, v, 255], i * 4)
              }
              return { data }
            }),
          }
          contexts.push(ctx)
          return ctx
        }
        return canvas
      },
    }
    return { doc, draws, contexts }
  }

  test('a 128 × 128 source becomes 64 × 64, smoothed in one step', () => {
    const { doc, draws } = fakeDoc()
    const img = { naturalWidth: 128, naturalHeight: 128 }
    const luma = artLuma(img, doc)
    expect(ART_DOTS).toBe(64)
    expect(luma).toBeInstanceOf(Float32Array)
    expect(luma).toHaveLength(64 * 64)
    expect(draws).toHaveLength(1)
    expect(draws[0].args).toEqual([img, 0, 0, 128, 128, 0, 0, 64, 64])
    expect(draws[0].ctx.imageSmoothingEnabled).toBe(true)
    expect(draws[0].ctx.imageSmoothingQuality).toBe('high')
    // The dim ramp (30–110 of 255), stretched: dark to full.
    expect(luma[0]).toBe(0)
    expect(luma[4095]).toBe(1)
  })

  test('a larger source is cropped square and halved step by step to under twice 64', () => {
    const { doc, draws } = fakeDoc()
    const img = { naturalWidth: 640, naturalHeight: 480 }
    expect(artLuma(img, doc)).toHaveLength(4096)
    const steps = draws.map(({ ctx, args: [source, ...rest] }) => [
      source === img ? 'img' : source.width,
      ...rest,
      ctx.canvas.width,
      ctx.imageSmoothingQuality,
    ])
    expect(steps).toEqual([
      ['img', 80, 0, 480, 480, 0, 0, 240, 240, 240, 'high'],
      [240, 0, 0, 240, 240, 0, 0, 120, 120, 120, 'high'],
      [120, 0, 0, 120, 120, 0, 0, 64, 64, 64, 'high'],
    ])
  })

  test('an odd side is halved rounding up', () => {
    const { doc, draws } = fakeDoc()
    artLuma({ naturalWidth: 301, naturalHeight: 301 }, doc)
    expect(draws.map(({ args }) => args.slice(7))).toEqual([
      [151, 151],
      [76, 76],
      [64, 64],
    ])
  })

  test('no canvas (jsdom), or an empty image: it throws (the load fails: the glyph)', () => {
    const img = { naturalWidth: 128, naturalHeight: 128 }
    expect(() => artLuma(img, fakeDoc({ context: false }).doc)).toThrow('no canvas')
    expect(() => artLuma({ naturalWidth: 0, naturalHeight: 0 }, fakeDoc().doc)).toThrow()
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null) // jsdom's, unlogged
    expect(() => artLuma(img, document)).toThrow('no canvas')
    vi.restoreAllMocks()
  })
})

describe('artLevels: five levels, with or without the contrast boost', () => {
  /** A diagonal ramp, 0 at the top left to 1 at the bottom right, as artLuma gives. */
  function ramp() {
    const luma = new Float32Array(64 * 64)
    for (let i = 0; i < luma.length; i++) luma[i] = ((i % 64) + Math.floor(i / 64)) / 126
    return luma
  }
  const sum = (a) => a.reduce((s, v) => s + v, 0)

  test('every level 0–4 on a ramp, boost or not', () => {
    for (const boost of [true, false]) {
      const levels = artLevels(ramp(), boost)
      expect(levels).toBeInstanceOf(Uint8Array)
      expect(levels).toHaveLength(64 * 64)
      expect(new Set(levels)).toEqual(new Set([0, 1, 2, 3, 4]))
      expect(levels[0]).toBe(0)
      expect(levels[4095]).toBe(4)
    }
  })

  test('the boost is gamma 1.8 before dithering: middle tones darker, so more contrast', () => {
    const luma = ramp()
    expect(ART_GAMMA).toBe(1.8)
    expect([...artLevels(luma, true)]).toEqual([...ditherLevels(applyGamma(luma, 1.8), 64, 5)])
    expect([...artLevels(luma, false)]).toEqual([...ditherLevels(luma, 64, 5)])
    expect([...artLevels(luma, true)]).not.toEqual([...artLevels(luma, false)])
    expect(sum(artLevels(luma, true))).toBeLessThan(sum(artLevels(luma, false)))
  })

  test('worked out once a picture and boost: the same array, the painter keeps its layer', () => {
    const luma = ramp()
    const on = artLevels(luma, true)
    const off = artLevels(luma, false)
    expect(artLevels(luma, true)).toBe(on)
    expect(artLevels(luma, false)).toBe(off)
    expect(off).not.toBe(on)
    expect(artLevels(ramp(), true)).not.toBe(on) // another picture
  })

  test('no picture: null', () => {
    expect(artLevels(null, true)).toBe(null)
    expect(artLevels(undefined, false)).toBe(null)
  })
})

test('undefined while loading, then the dots; loaded once', async () => {
  const load = vi.fn(async () => DOTS)
  const cache = createArtCache({ load })
  expect(cache.get('https://i.example.com/a.jpg')).toBe(undefined)
  expect(cache.get('https://i.example.com/a.jpg')).toBe(undefined) // not asked twice
  await settle()
  expect(cache.get('https://i.example.com/a.jpg')).toBe(DOTS)
  expect(load).toHaveBeenCalledOnce()
  expect(load).toHaveBeenCalledWith('https://i.example.com/a.jpg')
})

test('a failure is kept as null (the glyph shows), not tried again (Review Focus 3)', async () => {
  const load = vi.fn(async () => {
    throw new Error('502')
  })
  const cache = createArtCache({ load })
  cache.get('http://192.168.1.21:1400/getaa?s=1')
  await settle()
  for (let i = 0; i < 100; i++) expect(cache.get('http://192.168.1.21:1400/getaa?s=1')).toBe(null)
  expect(load).toHaveBeenCalledOnce()
})

describe('a failure, after 5 minutes', () => {
  const URL = 'http://192.168.1.21:1400/getaa?s=1'
  /** Let the load's promise chain run (timers are fake). */
  const flush = async () => {
    for (let i = 0; i < 5; i++) await Promise.resolve()
  }

  beforeEach(() => vi.useFakeTimers({ now: 0, toFake: ['Date'] }))
  afterEach(() => vi.useRealTimers())

  test('is tried again; the glyph stays while it loads, then the art shows', async () => {
    const load = vi.fn().mockRejectedValueOnce(new Error('502')).mockResolvedValueOnce(DOTS)
    const cache = createArtCache({ load })
    cache.get(URL)
    await flush()
    vi.setSystemTime(5 * 60 * 1000 - 1)
    expect(cache.get(URL)).toBe(null)
    await flush()
    expect(load).toHaveBeenCalledOnce() // not yet
    vi.setSystemTime(5 * 60 * 1000)
    expect(cache.get(URL)).toBe(null) // the glyph, while it is tried again
    expect(cache.get(URL)).toBe(null) // asked once
    await flush()
    expect(load).toHaveBeenCalledTimes(2)
    expect(cache.get(URL)).toBe(DOTS)
  })

  test('failing again, it waits another 5 minutes', async () => {
    const load = vi.fn(async () => {
      throw new Error('502')
    })
    const cache = createArtCache({ load })
    cache.get(URL)
    await flush()
    vi.setSystemTime(5 * 60 * 1000)
    cache.get(URL)
    await flush()
    vi.setSystemTime(10 * 60 * 1000 - 1)
    expect(cache.get(URL)).toBe(null)
    await flush()
    expect(load).toHaveBeenCalledTimes(2)
    vi.setSystemTime(10 * 60 * 1000)
    cache.get(URL)
    await flush()
    expect(load).toHaveBeenCalledTimes(3)
  })

  test('art that loaded is kept: never asked for again', async () => {
    const load = vi.fn(async () => DOTS)
    const cache = createArtCache({ load })
    cache.get(URL)
    await flush()
    vi.setSystemTime(60 * 60 * 1000)
    expect(cache.get(URL)).toBe(DOTS)
    await flush()
    expect(load).toHaveBeenCalledOnce()
  })
})

test('no art: null at once, nothing loaded', () => {
  const load = vi.fn()
  const cache = createArtCache({ load })
  expect(cache.get(null)).toBe(null)
  expect(cache.get('')).toBe(null)
  expect(load).not.toHaveBeenCalled()
})

test('keeps the 32 used last: the least recently used goes', async () => {
  const load = vi.fn(async () => DOTS)
  const cache = createArtCache({ load })
  for (let i = 0; i < 32; i++) cache.get(`u${i}`)
  await settle()
  cache.get('u0') // used again: now the newest
  cache.get('u32') // the 33rd: u1 goes
  await settle()
  expect(load).toHaveBeenCalledTimes(33)
  expect(cache.get('u0')).toBe(DOTS)
  expect(cache.get('u1')).toBe(undefined) // asked for afresh
  await settle()
  expect(load).toHaveBeenCalledTimes(34)
})
