import { describe, expect, test } from 'vitest'
import framesSource from './dots/frames.js?raw'
import * as format from './format.js'
import { hmmss, mss, pad2 } from './time.js'
import timeSource from './time.js?raw'

/** The modules a source file imports from. */
const imports = (source) => [...source.matchAll(/^import[^'"]*['"]([^'"]+)['"]/gm)].map((m) => m[1])

describe('a leaf module', () => {
  test('time.js imports nothing', () => {
    expect(imports(timeSource)).toEqual([])
  })

  test('the dot screens import only the dot engine and time.js (not format.js, api.js…)', () => {
    const outside = imports(framesSource).filter((path) => !/^\.\/[\w-]+\.js$/.test(path))
    expect(outside).toEqual(['../time.js'])
  })

  test('format.js still offers the same formatters', () => {
    expect([format.pad2, format.mss, format.hmmss]).toEqual([pad2, mss, hmmss])
  })
})

describe('mss', () => {
  test.each([
    [192, '3:12'],
    [0, '0:00'],
    [59, '0:59'],
    [600, '10:00'],
    [3725, '62:05'],
    [191.6, '3:11'],
  ])('%s s is "%s": minutes, then whole seconds', (seconds, text) =>
    expect(mss(seconds)).toBe(text))
})

describe('hmmss', () => {
  test.each([
    [5530, '1:32:10'],
    [524, '0:08:44'],
    [0, '0:00:00'],
    [36000, '10:00:00'],
    [59.9, '0:00:59'],
  ])('%s s is "%s": hours, minutes, then whole seconds', (seconds, text) =>
    expect(hmmss(seconds)).toBe(text))
})

describe('pad2', () => {
  test.each([
    [3, '03'],
    [0, '00'],
    [23, '23'],
    [100, '100'],
  ])('%i is "%s": at least two digits', (n, text) => expect(pad2(n)).toBe(text))
})
