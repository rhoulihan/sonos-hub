import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { createBuffer, setDot } from './buffer.js'
import { ART_CELLS, ART_DOTS } from './layout.js'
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
    expect(painter.paint(buf, new Uint8Array(64 * 64).fill(4))).toBe(false)
  })
})

describe('with a 2D context', () => {
  let ctx // the page canvas's
  let made // every other canvas's (sprites, dark dots, the art layer), as {canvas, ctx}

  /** A stand-in 2D context that records drawImage, arc and its gradients. */
  function fakeContext() {
    return {
      drawImage: vi.fn(),
      fillRect: vi.fn(),
      beginPath: vi.fn(),
      arc: vi.fn(),
      fill: vi.fn(),
      createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    }
  }

  beforeEach(() => {
    ctx = fakeContext()
    made = []
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function () {
      const c = fakeContext()
      made.push({ canvas: this, ctx: c })
      return c
    })
  })

  afterEach(() => vi.restoreAllMocks())

  /** A painter sized for `width` CSS px at `dpr`: by default 128 dots, 5.625 device px apart. */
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

  describe('cover art: a layer of 64 × 64 dots at half the pitch over cells 0–31', () => {
    const contextOf = (canvas) => made.find((m) => m.canvas === canvas).ctx
    /** The art layer the page was painted with last, where, and the layer's context. */
    function layerPainted() {
      const call = ctx.drawImage.mock.calls.findLast(([source]) => source.width < 720)
      return { layer: call[0], at: call.slice(1), lctx: contextOf(call[0]) }
    }
    /** The sprites drawn on the art layer: every drawImage after its dark dots. */
    const spritesOf = (lctx) => lctx.drawImage.mock.calls.slice(1)

    test('the art sits in cells 0–31: 64 dots a side', () => {
      expect(ART_CELLS).toBe(32)
      expect(ART_DOTS).toBe(64)
    })

    test('each art dot is a sprite centred at half pitch, inside the art cells', () => {
      const { p } = painter()
      const pitch = 720 / 128
      const fine = pitch / 2
      const art = new Uint8Array(64 * 64)
      art[0] = 4 // top left, full
      art[1 * 64 + 2] = 2 // (2, 1), half
      art[63 * 64 + 63] = 1 // bottom right, a quarter
      const buf = createBuffer(p.cols, DOT_ROWS)
      expect(p.paint(buf, art)).toBe(true)
      // The page: its dark dots, then the art layer at (0, 0) over the art cells.
      expect(ctx.drawImage).toHaveBeenCalledTimes(2)
      const { layer, at, lctx } = layerPainted()
      expect(at).toEqual([0, 0])
      expect(layer.width).toBe(Math.ceil(pitch * 32))
      expect(layer.height).toBe(Math.ceil(pitch * 32))
      // The layer: its own dark dots, then one sprite per lit art dot.
      expect(lctx.drawImage.mock.calls[0].slice(1)).toEqual([0, 0])
      const dots = spritesOf(lctx)
      expect(dots).toHaveLength(3)
      const want = [
        [0, 0],
        [2, 1],
        [63, 63],
      ]
      dots.forEach(([sprite, x, y], i) => {
        const [ax, ay] = want[i]
        expect(sprite.width).toBe(Math.ceil(fine * 1.5)) // scaled with the pitch
        expect(x + sprite.width / 2).toBeCloseTo((ax + 0.5) * fine)
        expect(y + sprite.height / 2).toBeCloseTo((ay + 0.5) * fine)
        expect((ax + 0.5) * fine).toBeLessThan(layer.width)
      })
      // Levels 4, 2 and 1 are the painter's brightness 1, 0.5 and 0.25: three different sprites.
      expect(new Set(dots.map(([sprite]) => sprite)).size).toBe(3)
    })

    test('the layer covers the art cells, rounding up: 32 × 5.640625 device px is 181', () => {
      const { p } = painter(361, 2)
      p.paint(createBuffer(p.cols, DOT_ROWS), new Uint8Array(64 * 64).fill(4))
      expect(layerPainted().layer.width).toBe(181)
    })

    test("the art's dark dots and glow are scaled to half pitch", () => {
      const { p } = painter()
      const fine = 720 / 128 / 2
      p.paint(createBuffer(p.cols, DOT_ROWS), new Uint8Array(64 * 64).fill(4))
      const { lctx } = layerPainted()
      const base = contextOf(lctx.drawImage.mock.calls[0][0])
      expect(base.arc).toHaveBeenCalledTimes(64 * 64)
      expect(base.arc.mock.calls[0]).toEqual([fine / 2, fine / 2, 0.32 * fine, 0, 2 * Math.PI])
      expect(base.arc.mock.calls[64 * 64 - 1][0]).toBeCloseTo(63.5 * fine)
      const sprite = contextOf(spritesOf(lctx)[0][0])
      expect(sprite.createRadialGradient.mock.calls[0][5]).toBeCloseTo(0.75 * fine)
    })

    test('the layer is drawn once a picture: frames that change only the text reuse it', () => {
      const { p } = painter()
      const art = new Uint8Array(64 * 64).fill(3)
      const buf = createBuffer(p.cols, DOT_ROWS)
      expect(p.paint(buf, art)).toBe(true)
      const { layer, lctx } = layerPainted()
      const drawn = lctx.drawImage.mock.calls.length
      for (let x = 40; x < 60; x++) {
        setDot(buf, x, 12) // the marquee moves
        ctx.drawImage.mockClear()
        expect(p.paint(buf, art)).toBe(true)
        expect(ctx.drawImage.mock.calls[1][0]).toBe(layer)
      }
      expect(lctx.drawImage.mock.calls.length).toBe(drawn)
      ctx.drawImage.mockClear()
      expect(p.paint(buf, art)).toBe(false) // nothing changed: nothing painted
      expect(ctx.drawImage).not.toHaveBeenCalled()
    })

    test('another picture, or none, is a change', () => {
      const { p } = painter()
      const buf = createBuffer(p.cols, DOT_ROWS)
      const a = new Uint8Array(64 * 64).fill(1)
      const b = new Uint8Array(64 * 64).fill(2)
      expect(p.paint(buf, a)).toBe(true)
      const { layer, lctx } = layerPainted()
      const drawn = lctx.drawImage.mock.calls.length
      expect(p.paint(buf, b)).toBe(true)
      expect(layerPainted().layer).toBe(layer) // the same canvas, drawn again
      expect(lctx.drawImage.mock.calls.length).toBe(2 * drawn)
      ctx.drawImage.mockClear()
      expect(p.paint(buf, null)).toBe(true) // the glyph's turn: no layer
      expect(ctx.drawImage).toHaveBeenCalledTimes(1)
    })

    test('a resize makes a new layer, with sprites for the new pitch', () => {
      const { p } = painter(360, 2) // half pitch 2.8125 device px: sprites 5 px
      const art = new Uint8Array(64 * 64).fill(2)
      p.paint(createBuffer(p.cols, DOT_ROWS), art)
      const before = layerPainted()
      expect(spritesOf(before.lctx)[0][0].width).toBe(5)
      p.resize(1280, 1) // 256 dots, 5 device px: half pitch 2.5, sprites 4 px
      ctx.drawImage.mockClear()
      expect(p.paint(createBuffer(p.cols, DOT_ROWS), art)).toBe(true)
      const after = layerPainted()
      expect(after.layer).not.toBe(before.layer)
      expect(after.layer.width).toBe(160)
      const sprites = spritesOf(after.lctx)
      expect(sprites).toHaveLength(64 * 64)
      expect(sprites[0][0].width).toBe(Math.ceil(2.5 * 1.5))
      expect(sprites[0][1] + sprites[0][0].width / 2).toBeCloseTo(0.5 * 2.5)
    })

    test('art of the wrong size is not drawn', () => {
      const { p } = painter()
      const buf = createBuffer(p.cols, DOT_ROWS)
      expect(p.paint(buf, new Uint8Array(1024).fill(1))).toBe(true)
      expect(ctx.drawImage).toHaveBeenCalledTimes(1) // the dark dots alone
    })
  })
})
