import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { ART_SIZE, artLevels, artUrl, createArtCache } from './art.js'

const DOTS = new Uint8Array(4096).fill(4)
const settle = () => new Promise((resolve) => setTimeout(resolve, 0))

test('art loads through the hub, which serves it same-origin for the canvas to read', () => {
  expect(artUrl('http://192.168.1.21:1400/getaa?s=1&u=x')).toBe(
    '/api/art?u=http%3A%2F%2F192.168.1.21%3A1400%2Fgetaa%3Fs%3D1%26u%3Dx',
  )
  expect(artUrl('https://i.scdn.co/image/ab67')).toBe(
    '/api/art?u=https%3A%2F%2Fi.scdn.co%2Fimage%2Fab67',
  )
})

test("the hub's own art (a path, as FAKE mode's covers are) is already same-origin", () => {
  expect(artUrl('/api/fake-art/sunrise.png')).toBe('/api/fake-art/sunrise.png')
  // Another host, however it is spelled, still goes through the hub (which refuses it).
  expect(artUrl('//example.com/a.png')).toBe('/api/art?u=%2F%2Fexample.com%2Fa.png')
  expect(artUrl('/\\example.com/a.png')).toBe('/api/art?u=%2F%5Cexample.com%2Fa.png')
})

describe('artLevels: the middle square, at 64 × 64, in five levels', () => {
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

  test('a 128 × 128 source becomes 64 × 64 levels, smoothed in one step', () => {
    const { doc, draws } = fakeDoc()
    const img = { naturalWidth: 128, naturalHeight: 128 }
    const levels = artLevels(img, doc)
    expect(ART_SIZE).toBe(64)
    expect(levels).toBeInstanceOf(Uint8Array)
    expect(levels).toHaveLength(64 * 64)
    expect(draws).toHaveLength(1)
    expect(draws[0].args).toEqual([img, 0, 0, 128, 128, 0, 0, 64, 64])
    expect(draws[0].ctx.imageSmoothingEnabled).toBe(true)
    expect(draws[0].ctx.imageSmoothingQuality).toBe('high')
    // The dim ramp, stretched: every level from dark to full.
    expect(new Set(levels)).toEqual(new Set([0, 1, 2, 3, 4]))
    expect(levels[0]).toBe(0)
    expect(levels[4095]).toBe(4)
  })

  test('a larger source is cropped square and halved step by step to under twice 64', () => {
    const { doc, draws } = fakeDoc()
    const img = { naturalWidth: 640, naturalHeight: 480 }
    expect(artLevels(img, doc)).toHaveLength(4096)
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
    artLevels({ naturalWidth: 301, naturalHeight: 301 }, doc)
    expect(draws.map(({ args }) => args.slice(7))).toEqual([
      [151, 151],
      [76, 76],
      [64, 64],
    ])
  })

  test('no canvas (jsdom), or an empty image: it throws, so the load fails; the glyph shows', () => {
    const img = { naturalWidth: 128, naturalHeight: 128 }
    expect(() => artLevels(img, fakeDoc({ context: false }).doc)).toThrow('no canvas')
    expect(() => artLevels({ naturalWidth: 0, naturalHeight: 0 }, fakeDoc().doc)).toThrow()
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null) // jsdom's, unlogged
    expect(() => artLevels(img, document)).toThrow('no canvas')
    vi.restoreAllMocks()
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
