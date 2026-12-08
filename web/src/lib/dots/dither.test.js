import { describe, expect, test } from 'vitest'
import {
  BAYER4,
  applyGamma,
  autoContrast,
  ditherBayer,
  ditherLevels,
  lumaFromRGBA,
} from './dither.js'

/** RGBA pixels, size × size, all one colour. */
function solid(r, g, b, size = 32) {
  const data = new Uint8ClampedArray(size * size * 4)
  for (let i = 0; i < size * size; i++) data.set([r, g, b, 255], i * 4)
  return data
}

const sum = (a) => a.reduce((s, v) => s + v, 0)

describe('BAYER4', () => {
  test('the 4 × 4 ordered-dither matrix', () => {
    expect(BAYER4).toEqual([0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5])
    expect([...BAYER4].sort((a, b) => a - b)).toEqual([...Array(16).keys()])
  })
})

describe('lumaFromRGBA', () => {
  test('white is 1 and black is 0', () => {
    expect([...lumaFromRGBA(solid(255, 255, 255))].every((v) => Math.abs(v - 1) < 1e-6)).toBe(true)
    expect(sum(lumaFromRGBA(solid(0, 0, 0)))).toBe(0)
  })

  test('weighs red, green and blue 0.3, 0.59 and 0.11', () => {
    expect(lumaFromRGBA(solid(255, 0, 0))[0]).toBeCloseTo(0.3)
    expect(lumaFromRGBA(solid(0, 255, 0))[0]).toBeCloseTo(0.59)
    expect(lumaFromRGBA(solid(0, 0, 255))[0]).toBeCloseTo(0.11)
  })

  test('one value a pixel, in order', () => {
    const data = solid(0, 0, 0, 4)
    data.set([255, 255, 255, 255], (1 * 4 + 2) * 4)
    const luma = lumaFromRGBA(data, 4)
    expect(luma).toBeInstanceOf(Float32Array)
    expect(luma).toHaveLength(16)
    expect(luma[6]).toBeCloseTo(1)
    expect(sum(luma)).toBeCloseTo(1)
  })
})

describe('ditherBayer', () => {
  const flat = (v, size = 32) => new Float32Array(size * size).fill(v)

  test('all white lights every dot', () => {
    const dots = ditherBayer(flat(1))
    expect(dots).toBeInstanceOf(Uint8Array)
    expect(dots).toHaveLength(1024)
    expect(sum(dots)).toBe(1024)
  })

  test('all black lights none', () => {
    expect(sum(ditherBayer(flat(0)))).toBe(0)
  })

  test('mid-grey lights 8 of every 4 × 4 block', () => {
    const dots = ditherBayer(flat(0.5))
    for (let by = 0; by < 32; by += 4) {
      for (let bx = 0; bx < 32; bx += 4) {
        let n = 0
        for (let y = by; y < by + 4; y++) for (let x = bx; x < bx + 4; x++) n += dots[y * 32 + x]
        expect(n).toBe(8)
      }
    }
  })

  test('a dot is lit where L > (BAYER4[(y % 4) * 4 + x % 4] + 0.5) / 16', () => {
    const dots = ditherBayer(flat(0.25), 4)
    expect([...dots]).toEqual(BAYER4.map((b) => (0.25 > (b + 0.5) / 16 ? 1 : 0)))
    expect(sum(dots)).toBe(4)
  })

  test('brighter grey lights more', () => {
    expect(sum(ditherBayer(flat(0.8)))).toBeGreaterThan(sum(ditherBayer(flat(0.3))))
  })
})

describe('ditherLevels: five brightness levels, ordered-dithered between neighbours', () => {
  const flat = (v, size = 64) => new Float32Array(size * size).fill(v)
  /** How many dots of each level 0–4 each 4 × 4 block of a size × size picture holds. */
  function blocks(levels, size = 64) {
    const counts = []
    for (let by = 0; by < size; by += 4) {
      for (let bx = 0; bx < size; bx += 4) {
        const n = [0, 0, 0, 0, 0]
        for (let y = by; y < by + 4; y++) {
          for (let x = bx; x < bx + 4; x++) n[levels[y * size + x]]++
        }
        counts.push(n)
      }
    }
    return counts
  }

  test('black is level 0 everywhere, white level 4', () => {
    const dark = ditherLevels(flat(0), 64)
    expect(dark).toBeInstanceOf(Uint8Array)
    expect(dark).toHaveLength(4096)
    expect(sum(dark)).toBe(0)
    expect([...ditherLevels(flat(1), 64)].every((v) => v === 4)).toBe(true)
  })

  test('0.5 falls on level 2: level 2 everywhere', () => {
    expect([...ditherLevels(flat(0.5), 64)].every((v) => v === 2)).toBe(true)
  })

  test('0.375, half-way between levels 1 and 2: half of each, in every 4 × 4 block', () => {
    for (const n of blocks(ditherLevels(flat(0.375), 64))) expect(n).toEqual([0, 8, 8, 0, 0])
  })

  test('a dot steps up where its share of the way beats its Bayer threshold', () => {
    // 0.3 is 1.2 levels: level 1, and level 2 where 0.2 > (BAYER4[…] + 0.5) / 16.
    const levels = ditherLevels(flat(0.3, 4), 4)
    expect([...levels]).toEqual(BAYER4.map((b) => (0.2 > (b + 0.5) / 16 ? 2 : 1)))
  })

  test('out of range is clamped; other level counts work', () => {
    expect([...ditherLevels(flat(-0.5, 4), 4)].every((v) => v === 0)).toBe(true)
    expect([...ditherLevels(flat(1.5, 4), 4)].every((v) => v === 4)).toBe(true)
    expect([...ditherLevels(flat(1, 4), 4, 2)].every((v) => v === 1)).toBe(true)
  })

  test('the default size is 64', () => {
    expect(ditherLevels(flat(0.5))).toHaveLength(4096)
  })
})

describe('autoContrast: the 2nd to 98th percentile stretched to 0–1', () => {
  test('a picture of 0.4 to 0.6 becomes 0 to 1', () => {
    const luma = new Float32Array(64 * 64)
    for (let i = 0; i < luma.length; i++) luma[i] = i < luma.length / 2 ? 0.4 : 0.6
    const out = autoContrast(luma)
    expect(out).toBeInstanceOf(Float32Array)
    expect(out).toHaveLength(luma.length)
    expect(out[0]).toBe(0)
    expect(out[luma.length - 1]).toBe(1)
    expect(new Set(out)).toEqual(new Set([0, 1]))
  })

  test('a ramp keeps its order, and its ends past the percentiles are clamped', () => {
    const luma = new Float32Array(1000)
    for (let i = 0; i < luma.length; i++) luma[i] = 0.4 + (0.2 * i) / 999
    const out = autoContrast(luma)
    expect(out[0]).toBe(0)
    expect(out[999]).toBe(1)
    expect(out[10]).toBe(0) // under the 2nd percentile
    expect(out[990]).toBe(1) // over the 98th
    expect(out[500]).toBeCloseTo(0.5, 2)
    for (let i = 1; i < out.length; i++) expect(out[i]).toBeGreaterThanOrEqual(out[i - 1])
  })

  test('a few outliers do not set the range', () => {
    const luma = new Float32Array(1000).fill(0.5)
    for (let i = 0; i < 500; i++) luma[i] = 0.3
    luma[0] = 0 // under 2 %: ignored
    luma[999] = 1
    const out = autoContrast(luma)
    expect(out[1]).toBe(0)
    expect(out[998]).toBe(1)
  })

  test('a flat picture is left as it is: no divide by zero', () => {
    const luma = new Float32Array(64 * 64).fill(0.3)
    const out = autoContrast(luma)
    expect(out).not.toBe(luma) // a copy
    expect([...out]).toEqual([...luma])
    expect([...autoContrast(new Float32Array(16))].every((v) => v === 0)).toBe(true)
  })

  test('the input is not changed', () => {
    const luma = Float32Array.from([0.4, 0.6, 0.5, 0.45])
    autoContrast(luma)
    expect([...luma]).toEqual([...Float32Array.from([0.4, 0.6, 0.5, 0.45])])
  })
})

describe('applyGamma: luminance to the power g, darkening the middle tones', () => {
  test('0 and 1 stay; between them falls by the power', () => {
    const out = applyGamma(Float32Array.from([0, 0.25, 0.5, 1]), 1.8)
    expect(out).toBeInstanceOf(Float32Array)
    expect(out[0]).toBe(0)
    expect(out[1]).toBeCloseTo(0.25 ** 1.8)
    expect(out[2]).toBeCloseTo(0.5 ** 1.8) // 0.287
    expect(out[3]).toBe(1)
  })

  test('a copy: the input is not changed', () => {
    const luma = Float32Array.from([0.5, 0.2])
    const out = applyGamma(luma, 2)
    expect(out).not.toBe(luma)
    expect([...luma]).toEqual([...Float32Array.from([0.5, 0.2])])
  })

  test('out of range is clamped; NaN is dark', () => {
    expect([...applyGamma(Float32Array.from([-0.5, 1.5, NaN]), 1.8)]).toEqual([0, 1, 0])
  })

  test('a gamma that is not a positive number leaves the picture as it is', () => {
    const luma = Float32Array.from([0.25, 0.5])
    for (const g of [1, 0, -2, NaN, undefined]) expect([...applyGamma(luma, g)]).toEqual([...luma])
  })
})
