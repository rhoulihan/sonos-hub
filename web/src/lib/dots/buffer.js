/**
 * A dot buffer: cols × rows brightness values, 0 (dark) to 1 (fully lit), row by row. Drawing
 * keeps the brighter of what is there and what is drawn. Text is set in the 5 × 7 font, six
 * columns a glyph.
 */
import { GLYPHS, foldText } from './font.js'

/** The spaces between a scrolling line's end and its next start. */
const MARQUEE_GAP = 3

/** A dark buffer of cols × rows dots. */
export const createBuffer = (cols, rows) => ({ cols, rows, data: new Float32Array(cols * rows) })

/** Darkens every dot. */
export function clear(buf) {
  buf.data.fill(0)
}

/** Lights the dot nearest (x, y) to at least v; a dot off the buffer is ignored. */
export function setDot(buf, x, y, v = 1) {
  x = Math.round(x)
  y = Math.round(y)
  if (x >= 0 && x < buf.cols && y >= 0 && y < buf.rows) {
    const i = y * buf.cols + x
    if (v > buf.data[i]) buf.data[i] = v
  }
}

/** The width of text in columns: six a glyph (five dots and a gap), times the scale. */
export const textWidth = (text, scale = 1) => foldText(text).length * 6 * scale

/** A scrolling line's offset at time t, for a loop period columns wide. */
const scrolled = (period, t, speed) =>
  period ? ((Math.floor(t * speed) % period) + period) % period : 0

/**
 * Draws text (folded to the font) with its top-left dot at (x, y), each dot a scale × scale block
 * of brightness v, lighting only columns clip0 ≤ x < clip1. Returns the x after the last glyph,
 * x + 6n × scale, however much was clipped.
 */
export function drawText(buf, text, x, y, opts = {}) {
  return drawGlyphs(buf, foldText(text), x, y, opts)
}

/**
 * drawText for text already folded, which is all single UTF-16 units and so can be indexed.
 * Drawing starts at the first glyph that can reach the clip.
 */
function drawGlyphs(buf, glyphs, x, y, { scale = 1, v = 1, clip0 = 0, clip1 = buf.cols } = {}) {
  const lo = Math.max(0, clip0)
  const hi = Math.min(buf.cols, clip1)
  const step = 6 * scale
  for (let i = Math.max(0, Math.floor((lo - x) / step)); i < glyphs.length; i++) {
    const left = x + i * step
    if (left >= hi) break
    if (left + 5 * scale <= lo) continue
    const rows = GLYPHS[glyphs[i]]
    for (let r = 0; r < 7; r++) {
      for (let c = 0; c < 5; c++) {
        if (rows[r][c] !== '1') continue
        for (let b = 0; b < scale; b++) {
          const px = Math.round(left + c * scale + b)
          if (px < lo || px >= hi) continue
          for (let a = 0; a < scale; a++) setDot(buf, px, y + r * scale + a, v)
        }
      }
    }
  }
  return x + glyphs.length * step
}

/**
 * How far a scrolling line has moved at time t (seconds), at speed columns a second: 0 at t = 0,
 * and periodic in textWidth(text + gap spaces), so the loop is seamless.
 */
export function marqueeX(text, t, speed = 16, gap = MARQUEE_GAP) {
  return scrolled(textWidth(text + ' '.repeat(gap)), t, speed)
}

/**
 * Text in the columns x0 ≤ x < x1 at row y: still at x0 when it fits, otherwise scrolling left
 * (marqueeX) and clipped to those columns. A fixed t gives a still, truncated line.
 */
export function drawFitted(buf, text, x0, x1, y, t, { speed = 16, v = 1 } = {}) {
  const glyphs = foldText(text)
  const clip = { v, clip0: x0, clip1: x1 }
  // The last glyph's gap column may fall outside.
  if (glyphs.length * 6 - 1 <= x1 - x0) {
    drawGlyphs(buf, glyphs, x0, y, clip)
    return
  }
  const loop = glyphs + ' '.repeat(MARQUEE_GAP)
  const period = loop.length * 6
  for (let x = x0 - scrolled(period, t, speed); x < x1; x += period) {
    drawGlyphs(buf, loop, x, y, clip)
  }
}

/**
 * Text as lines for a display cols dots wide: words wrapped at floor(cols / 6) characters, a
 * word longer than a line split across lines. Characters are counted as code points.
 */
export function wrapText(text, cols) {
  const width = Math.max(1, Math.floor(cols / 6))
  const lines = []
  let line = ''
  let length = 0
  for (const word of String(text ?? '').split(/\s+/)) {
    if (!word) continue
    let chars = Array.from(word)
    if (length && length + 1 + chars.length <= width) {
      line += ` ${word}`
      length += 1 + chars.length
      continue
    }
    if (length) lines.push(line)
    while (chars.length > width) {
      lines.push(chars.slice(0, width).join(''))
      chars = chars.slice(width)
    }
    line = chars.join('')
    length = chars.length
  }
  if (length) lines.push(line)
  return lines
}

/** A straight line of dots from (x0, y0) to (x1, y1), both ends lit (rounded). */
export function line(buf, x0, y0, x1, y1, v = 1) {
  const n = Math.ceil(Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0))) || 1
  for (let i = 0; i <= n; i++) setDot(buf, x0 + ((x1 - x0) * i) / n, y0 + ((y1 - y0) * i) / n, v)
}

/** A ring of radius r around (cx, cy). */
export function circle(buf, cx, cy, r, v = 1) {
  if (r <= 0) {
    setDot(buf, cx, cy, v)
    return
  }
  for (let a = 0; a < 2 * Math.PI; a += 0.6 / r) {
    setDot(buf, cx + r * Math.cos(a), cy + r * Math.sin(a), v)
  }
}
