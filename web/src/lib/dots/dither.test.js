import { describe, expect, test } from 'vitest'
import { BAYER4, ditherBayer, lumaFromRGBA } from './dither.js'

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
