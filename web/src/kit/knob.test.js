import { describe, expect, test } from 'vitest'
import { dragValue, keyValue, snap, validStep } from './knob.js'

describe('dragValue', () => {
  test('up increases, one step per 6 px', () => {
    expect(dragValue(0, -30, 1, -10, 10)).toBe(5)
  })

  test('clamped to max', () => {
    expect(dragValue(9, -60, 1, -10, 10)).toBe(10)
  })

  test('down decreases, rounded to the nearest step', () => {
    expect(dragValue(0, 13, 1, -10, 10)).toBe(-2)
  })

  test('clamped to min', () => {
    expect(dragValue(-8, 600, 1, -10, 10)).toBe(-10)
  })

  test('steps of step, and pxPerStep', () => {
    expect(dragValue(0, -40, 5, -100, 100, 10)).toBe(20)
  })

  test('no movement leaves the value', () => {
    expect(dragValue(3, 0, 1, -10, 10)).toBe(3)
  })
})

describe('snap', () => {
  test('to the nearest step from min, then into range', () => {
    expect(snap(3.4, 1, -10, 10)).toBe(3)
    expect(snap(7, 5, 0, 100)).toBe(5)
    expect(snap(8, 5, 0, 100)).toBe(10)
    expect(snap(120, 5, 0, 100)).toBe(100)
    expect(snap(-3, 1, 0, 100)).toBe(0)
  })

  test('decimal steps land on clean numbers', () => {
    expect(snap(0.1 + 0.2, 0.1, 0, 1)).toBe(0.3)
  })
})

describe('keyValue', () => {
  const key = (k, value) => keyValue(k, value, 1, -10, 10)

  test('arrows step by step', () => {
    expect(key('ArrowUp', 3)).toBe(4)
    expect(key('ArrowRight', 3)).toBe(4)
    expect(key('ArrowDown', 3)).toBe(2)
    expect(key('ArrowLeft', 3)).toBe(2)
  })

  test('page keys move a tenth of the range', () => {
    expect(key('PageUp', 3)).toBe(5)
    expect(key('PageDown', 3)).toBe(1)
    expect(keyValue('PageUp', 0, 1, -100, 100)).toBe(20)
  })

  test('a page is at least one step', () => {
    expect(keyValue('PageUp', 1, 1, 0, 4)).toBe(2)
  })

  test('Home and End go to min and max', () => {
    expect(key('Home', 3)).toBe(-10)
    expect(key('End', 3)).toBe(10)
  })

  test('clamped at the ends', () => {
    expect(key('ArrowUp', 10)).toBe(10)
    expect(key('PageDown', -9)).toBe(-10)
  })

  test('null for any other key', () => {
    expect(key('Enter', 3)).toBeNull()
    expect(key('Tab', 3)).toBeNull()
  })
})

describe('a step that is not positive counts as 1', () => {
  test.each([0, -1, Number.NaN, undefined])('step %s', (step) => {
    expect(validStep(step)).toBe(1)
    expect(snap(3.4, step, -10, 10)).toBe(3)
    expect(dragValue(0, -30, step, -10, 10)).toBe(5)
    expect(keyValue('ArrowUp', 3, step, -10, 10)).toBe(4)
    expect(keyValue('PageUp', 3, step, -10, 10)).toBe(5)
  })

  test('a positive step is kept', () => {
    expect(validStep(0.5)).toBe(0.5)
  })
})
