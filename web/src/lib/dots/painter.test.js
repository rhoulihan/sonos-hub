import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { createBuffer, setDot } from './buffer.js'
import { DOT_ROWS, LEVELS, createPainter, dotCols, levelOf } from './painter.js'

describe('dotCols: 32 dots tall; 128 wide under 600 px, else min(256, floor(width / 4))', () => {
  test.each([
    [320, 128],
    [599, 128],
    [600, 150],
    [803, 200],
    [1024, 256],
    [2000, 256],
  ])('%i px → %i columns', (width, cols) => {
    expect(dotCols(width)).toBe(cols)
    expect(DOT_ROWS).toBe(32)
  })
})

describe('levelOf: five brightness levels', () => {
  test.each([
    [0, 0],
    [-1, 0],
    [0.01, 1],
    [0.2, 1],
    [0.25, 2],
    [0.5, 3],
    [0.85, 5],
    [1, 5],
    [7, 5],
  ])('%f → %i', (v, level) => {
    expect(levelOf(v)).toBe(level)
    expect(LEVELS).toBe(5)
  })
})

describe('in jsdom, where a canvas has no 2D context', () => {
  test('the painter does nothing, and nothing throws', () => {
    const canvas = document.createElement('canvas')
    vi.spyOn(canvas, 'getContext').mockReturnValue(null)
    const painter = createPainter(canvas)
    painter.resize(360, 2)
    const buf = createBuffer(painter.cols, DOT_ROWS)
    setDot(buf, 3, 3)
    expect(painter.paint(buf)).toBe(false)
  })
})

describe('with a 2D context', () => {
  let ctx

  /** A stand-in 2D context that records drawImage. */
  function fakeContext() {
    return {
      drawImage: vi.fn(),
      fillRect: vi.fn(),
      clearRect: vi.fn(),
      beginPath: vi.fn(),
      arc: vi.fn(),
      fill: vi.fn(),
      createRadialGradient: () => ({ addColorStop: vi.fn() }),
    }
  }

  beforeEach(() => {
    ctx = fakeContext()
    // Every canvas, the sprites' too, gets one; the page's canvas is checked through `ctx`.
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => fakeContext())
  })

  afterEach(() => vi.restoreAllMocks())

  function painter(width = 360, dpr = 2) {
    const canvas = document.createElement('canvas')
    canvas.getContext = () => ctx
    const p = createPainter(canvas)
    p.resize(width, dpr)
    return { p, canvas }
  }

  test('sizes the canvas to the dots: device pixels, and a CSS height', () => {
    const { p, canvas } = painter(360, 2)
    expect(p.cols).toBe(128)
    expect(canvas.width).toBe(720)
    expect(canvas.height).toBe(Math.round((720 / 128) * 32))
    expect(canvas.style.height).toBe(`${canvas.height / 2}px`)
  })

  test('draws the dark dots, then one sprite per lit dot, with drawImage', () => {
    const { p } = painter()
    const buf = createBuffer(p.cols, DOT_ROWS)
    setDot(buf, 0, 0, 1)
    setDot(buf, 5, 7, 0.25)
    expect(p.paint(buf)).toBe(true)
    expect(ctx.drawImage).toHaveBeenCalledTimes(3) // the dark dots, then two lit
    // Different brightness, different sprites.
    expect(ctx.drawImage.mock.calls[1][0]).not.toBe(ctx.drawImage.mock.calls[2][0])
  })

  test('paints only when the dots change', () => {
    const { p } = painter()
    const buf = createBuffer(p.cols, DOT_ROWS)
    setDot(buf, 1, 1)
    expect(p.paint(buf)).toBe(true)
    ctx.drawImage.mockClear()
    expect(p.paint(buf)).toBe(false)
    expect(ctx.drawImage).not.toHaveBeenCalled()
    buf.data[0] = 0.01 // the faintest dot still shows: a change
    expect(p.paint(buf)).toBe(true)
  })

  test('a resize to the same columns, pitch and pixel ratio changes nothing', () => {
    const { p, canvas } = painter(360, 2)
    const buf = createBuffer(p.cols, DOT_ROWS)
    expect(p.paint(buf)).toBe(true)
    const calls = HTMLCanvasElement.prototype.getContext.mock.calls.length
    p.resize(360, 2)
    expect(p.paint(buf)).toBe(false) // not cleared, so nothing to paint again
    expect(HTMLCanvasElement.prototype.getContext.mock.calls.length).toBe(calls) // no new sprites
    expect(canvas.width).toBe(720)
    p.resize(360, 3) // another pixel ratio: sized again
    expect(canvas.width).toBe(1080)
  })

  test('a resize paints afresh, and a buffer of the wrong width is not painted', () => {
    const { p } = painter(360)
    const buf = createBuffer(128, DOT_ROWS)
    expect(p.paint(buf)).toBe(true)
    p.resize(361, 2)
    expect(p.paint(buf)).toBe(true)
    p.resize(1280, 1)
    expect(p.paint(buf)).toBe(false)
  })
})
