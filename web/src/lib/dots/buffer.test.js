import { describe, expect, test } from 'vitest'
import { dot, lit, picture } from '../../../test/dots.js'
import {
  circle,
  clear,
  createBuffer,
  drawFitted,
  drawText,
  line,
  marqueeX,
  setDot,
  textWidth,
  wrapText,
} from './buffer.js'
import { glyph } from './font.js'

/** How many dots a glyph lights. */
const ones = (ch) => glyph(ch).join('').split('1').length - 1

describe('createBuffer and clear', () => {
  test('a dark buffer of cols × rows', () => {
    const buf = createBuffer(128, 32)
    expect(buf.cols).toBe(128)
    expect(buf.rows).toBe(32)
    expect(buf.data).toBeInstanceOf(Float32Array)
    expect(buf.data).toHaveLength(128 * 32)
    expect(lit(buf)).toBe(0)
  })

  test('clear darkens every dot', () => {
    const buf = createBuffer(8, 4)
    buf.data.fill(0.5)
    clear(buf)
    expect(lit(buf)).toBe(0)
  })
})

describe('setDot', () => {
  test('rounds the position', () => {
    const buf = createBuffer(8, 4)
    setDot(buf, 2.4, 0.6)
    expect(dot(buf, 2, 1)).toBe(1)
    expect(lit(buf)).toBe(1)
  })

  test('ignores dots off the buffer', () => {
    const buf = createBuffer(8, 4)
    for (const [x, y] of [[-1, 0], [8, 0], [0, -1], [0, 4], [7.6, 0], [NaN, 0]]) setDot(buf, x, y)
    expect(lit(buf)).toBe(0)
  })

  test('keeps the brighter of the two', () => {
    const buf = createBuffer(8, 4)
    setDot(buf, 1, 1, 0.5)
    setDot(buf, 1, 1, 0.3)
    expect(dot(buf, 1, 1)).toBe(0.5)
    setDot(buf, 1, 1)
    expect(dot(buf, 1, 1)).toBe(1)
  })
})

describe('textWidth', () => {
  test('six columns a glyph, times the scale', () => {
    expect(textWidth('ABC')).toBe(18)
    expect(textWidth('ABC', 2)).toBe(36)
  })

  test('counts glyphs after folding', () => {
    expect(textWidth('Straße')).toBe(42)
    expect(textWidth('😀')).toBe(6)
    expect(textWidth(null)).toBe(0)
  })
})

describe('drawText', () => {
  test('returns x + 6n', () => {
    const buf = createBuffer(128, 32)
    expect(drawText(buf, 'ABC', 10, 0)).toBe(28)
    expect(drawText(buf, 'ABC', 10, 0, { scale: 2 })).toBe(46)
    expect(drawText(buf, 'ß', 10, 0)).toBe(22)
  })

  test('lights the glyph rows, top-left at x, y', () => {
    const buf = createBuffer(128, 32)
    drawText(buf, 'T', 3, 2)
    expect(picture(buf, 3, 2, 8, 9)).toBe(glyph('T').join('\n').replace(/1/g, '#').replace(/0/g, '.'))
    expect(lit(buf)).toBe(ones('T'))
  })

  test('scale 2 makes each dot a 2 × 2 block', () => {
    const buf = createBuffer(128, 32)
    drawText(buf, 'A', 0, 0, { scale: 2 })
    expect(lit(buf)).toBe(4 * ones('A'))
    expect(lit(buf, 0, 0, 10, 14)).toBe(4 * ones('A'))
  })

  test('draws at brightness v', () => {
    const buf = createBuffer(128, 32)
    drawText(buf, 'I', 0, 0, { v: 0.4 })
    expect(new Set(buf.data.filter((v) => v > 0))).toEqual(new Set([Math.fround(0.4)]))
  })

  test('respects the clip', () => {
    const buf = createBuffer(128, 32)
    const end = drawText(buf, 'HHHH', 0, 0, { clip0: 6, clip1: 12 })
    expect(end).toBe(24)
    expect(lit(buf, 0, 0, 6, 32)).toBe(0)
    expect(lit(buf, 12, 0, 128, 32)).toBe(0)
    expect(lit(buf)).toBe(ones('H'))
  })

  test('clips by default to the buffer, and draws nothing past it', () => {
    const buf = createBuffer(16, 8)
    expect(() => drawText(buf, 'WIDER THAN THE BUFFER', -30, 0)).not.toThrow()
    expect(lit(buf)).toBeGreaterThan(0)
  })

  test('a character with no glyph draws a box', () => {
    const a = createBuffer(16, 8)
    const b = createBuffer(16, 8)
    drawText(a, '日', 0, 0)
    drawText(b, '□', 0, 0)
    expect(picture(a)).toBe(picture(b))
  })
})

describe('marqueeX', () => {
  test('moves speed columns a second', () => {
    expect(marqueeX('HELLO', 0)).toBe(0)
    expect(marqueeX('HELLO', 1)).toBe(16)
    expect(marqueeX('HELLO', 1, 10)).toBe(10)
  })

  test('is periodic in the width of the text and its gap', () => {
    const period = textWidth('HELLO   ') / 16
    for (const t of [0, 0.25, 1.5, 2.75, 7.125]) {
      expect(marqueeX('HELLO', t + period)).toBe(marqueeX('HELLO', t))
      expect(marqueeX('HELLO', t + 3 * period)).toBe(marqueeX('HELLO', t))
    }
  })

  test('stays within one period, whatever t', () => {
    for (const t of [-5.5, 0, 2.9, 1000.3]) {
      const x = marqueeX('HELLO', t)
      expect(x).toBeGreaterThanOrEqual(0)
      expect(x).toBeLessThan(textWidth('HELLO   '))
    }
  })

  test('nothing to scroll is 0', () => {
    expect(marqueeX('', 3, 16, 0)).toBe(0)
  })
})

describe('wrapText', () => {
  const text = "Spotify refused the hub: check the app owner's Premium and the app's user list"

  test('lines of at most floor(cols / 6) characters that rejoin to the text', () => {
    const lines = wrapText(text, 128)
    expect(lines.length).toBeGreaterThan(1)
    for (const l of lines) expect(l.length).toBeLessThanOrEqual(21)
    expect(lines.join(' ')).toBe(text)
  })

  test('wider buffers take longer lines', () => {
    const lines = wrapText(text, 256)
    for (const l of lines) expect(l.length).toBeLessThanOrEqual(42)
    expect(lines.join(' ')).toBe(text)
    expect(lines.length).toBeLessThan(wrapText(text, 128).length)
  })

  test('fills each line as far as it can', () => {
    expect(wrapText('one two three four five six', 60)).toEqual(['one two', 'three four', 'five six'])
  })

  test('a word longer than a line is split', () => {
    expect(wrapText('A'.repeat(50), 128)).toEqual(['A'.repeat(21), 'A'.repeat(21), 'A'.repeat(8)])
    expect(wrapText(`ok ${'B'.repeat(25)} end`, 128)).toEqual(['ok', 'B'.repeat(21), 'BBBB end'])
  })

  test('counts characters, not UTF-16 units', () => {
    expect(wrapText('😀'.repeat(22), 128)).toEqual(['😀'.repeat(21), '😀'])
  })

  test('no text, no lines', () => {
    expect(wrapText('', 128)).toEqual([])
    expect(wrapText('   ', 128)).toEqual([])
    expect(wrapText(null, 128)).toEqual([])
  })
})

describe('line', () => {
  test('lights both ends and every dot between', () => {
    const buf = createBuffer(16, 8)
    line(buf, 2, 3, 9, 3, 1)
    expect(lit(buf)).toBe(8)
    expect(lit(buf, 2, 3, 10, 4)).toBe(8)
  })

  test('a diagonal', () => {
    const buf = createBuffer(16, 8)
    line(buf, 0, 0, 5, 5, 0.7)
    for (let i = 0; i <= 5; i++) expect(dot(buf, i, i)).toBeCloseTo(0.7)
    expect(lit(buf)).toBe(6)
  })

  test('a fractional length still reaches its end', () => {
    const buf = createBuffer(16, 8)
    line(buf, 0, 0, 7.6, 0)
    expect(dot(buf, 8, 0)).toBe(1)
    expect(lit(buf)).toBe(9)
    line(buf, 0, 2, 2.5, 6.4)
    expect(dot(buf, 3, 6)).toBe(1)
  })

  test('a point', () => {
    const buf = createBuffer(16, 8)
    line(buf, 4, 4, 4, 4)
    expect(lit(buf)).toBe(1)
  })
})

describe('circle', () => {
  test('a ring of radius r around the centre', () => {
    const buf = createBuffer(40, 40)
    circle(buf, 20, 20, 12, 1)
    expect(lit(buf)).toBeGreaterThan(40)
    for (let y = 0; y < 40; y++) {
      for (let x = 0; x < 40; x++) {
        if (dot(buf, x, y)) expect(Math.abs(Math.hypot(x - 20, y - 20) - 12)).toBeLessThan(1)
      }
    }
    for (const [x, y] of [[32, 20], [8, 20], [20, 32], [20, 8]]) expect(dot(buf, x, y)).toBe(1)
  })

  test('a radius of 0 is a dot', () => {
    const buf = createBuffer(8, 8)
    circle(buf, 3, 3, 0, 1)
    expect(lit(buf)).toBe(1)
  })
})

describe('drawFitted', () => {
  test('text that fits is drawn still at x0', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    drawFitted(a, 'KITCHEN', 36, 128, 1, 0)
    drawFitted(b, 'KITCHEN', 36, 128, 1, 9.3)
    drawText(b, 'KITCHEN', 36, 1)
    expect(picture(a)).toBe(picture(b))
  })

  test('the last column may be the glyph gap', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    const text = 'X'.repeat(21)
    drawFitted(a, text, 3, 128, 0, 0)
    drawFitted(b, text, 3, 128, 0, 5)
    expect(lit(a, 127, 0, 128, 7)).toBeGreaterThan(0)
    expect(picture(a)).toBe(picture(b))
  })

  test('text too long scrolls within [x0, x1)', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    const text = 'TAKE FIVE · DAVE BRUBECK QUARTET · TIME OUT'
    drawFitted(a, text, 36, 120, 11, 0)
    drawFitted(b, text, 36, 120, 11, 1)
    expect(picture(a)).not.toBe(picture(b))
    for (const buf of [a, b]) {
      expect(lit(buf, 0, 0, 36, 32)).toBe(0)
      expect(lit(buf, 120, 0, 128, 32)).toBe(0)
      expect(lit(buf, 36, 11, 120, 18)).toBe(lit(buf))
    }
  })

  test('at t = 0 a scrolling line starts like still text', () => {
    const a = createBuffer(128, 32)
    const b = createBuffer(128, 32)
    const text = 'A TITLE FAR TOO LONG FOR THE LINE'
    drawFitted(a, text, 36, 128, 11, 0)
    drawText(b, text, 36, 11, { clip0: 36, clip1: 128 })
    expect(picture(a)).toBe(picture(b))
  })

  test('the scroll wraps around with no gap in the loop', () => {
    const buf = createBuffer(128, 32)
    const text = 'LONG LINE OF TEXT THAT IS WIDE'
    const period = textWidth(`${text}   `) / 16
    for (let t = 0; t < period; t += 0.5) {
      buf.data.fill(0)
      drawFitted(buf, text, 0, 128, 0, t)
      expect(lit(buf)).toBeGreaterThan(40)
    }
  })
})
