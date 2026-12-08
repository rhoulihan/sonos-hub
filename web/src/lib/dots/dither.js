/**
 * Pictures as dots: a size × size luminance sample, ordered-dithered (4 × 4 Bayer), to one bit
 * (the glyphs) or to brightness levels (cover art), after stretching its contrast.
 */

/** The 4 × 4 Bayer matrix, row by row: each dot's threshold rank, 0 lit first. */
export const BAYER4 = Object.freeze([0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5])

/** The share of a picture's dots autoContrast lets go past black, and past white. */
const CLIP = 0.02
/** A picture whose 2nd to 98th percentile spans less than this is left as it is. */
const MIN_SPAN = 1 / 64

/** The threshold (0–1) of the dot at (x, y): (BAYER4[(y % 4) * 4 + x % 4] + 0.5) / 16. */
const threshold = (x, y) => (BAYER4[(y % 4) * 4 + (x % 4)] + 0.5) / 16

/** The luminance (0–1) of each pixel of size × size RGBA data, (0.3R + 0.59G + 0.11B) / 255. */
export function lumaFromRGBA(data, size = 32) {
  const luma = new Float32Array(size * size)
  for (let i = 0; i < luma.length; i++) {
    luma[i] = (0.3 * data[i * 4] + 0.59 * data[i * 4 + 1] + 0.11 * data[i * 4 + 2]) / 255
  }
  return luma
}

/** 1 where a size × size luminance beats its Bayer threshold, (BAYER4[…] + 0.5) / 16; else 0. */
export function ditherBayer(luma, size = 32) {
  const dots = new Uint8Array(size * size)
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) dots[y * size + x] = luma[y * size + x] > threshold(x, y) ? 1 : 0
  }
  return dots
}

/**
 * A size × size luminance as `levels` brightness levels, 0 to levels − 1: each dot is the level at
 * or under its luminance × (levels − 1), one up where the part of the way to the next beats its
 * Bayer threshold. So 0.375 of five levels is half level 1 and half level 2 in every 4 × 4 block.
 * Luminance outside 0–1 is clamped.
 */
export function ditherLevels(luma, size = 64, levels = 5) {
  const out = new Uint8Array(size * size)
  const top = levels - 1
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const i = y * size + x
      const v = Math.min(Math.max(luma[i], 0), 1) * top
      const level = Math.floor(v)
      out[i] = v - level > threshold(x, y) ? level + 1 : level
    }
  }
  return out
}

/**
 * The luminance stretched so its 2nd percentile is 0 and its 98th is 1 (the 2 % past either end
 * clamped): a dim or washed-out cover uses every level. A copy; a picture flatter than MIN_SPAN
 * comes back as it is (stretching would only show its noise, and a flat one would divide by 0).
 */
export function autoContrast(luma) {
  const out = Float32Array.from(luma)
  const n = luma.length
  if (!n) return out
  const sorted = Float32Array.from(luma).sort()
  const lo = sorted[Math.floor(CLIP * (n - 1))]
  const hi = sorted[Math.ceil((1 - CLIP) * (n - 1))]
  const span = hi - lo
  if (!(span >= MIN_SPAN)) return out
  for (let i = 0; i < n; i++) out[i] = Math.min(Math.max((luma[i] - lo) / span, 0), 1)
  return out
}

/**
 * Each luminance to the power `g`, clamped to 0–1 (NaN is dark): g > 1 darkens the middle tones
 * and leaves black and white, so dark covers stand out from their background. A copy; a `g` that
 * is not a positive number leaves the picture as it is.
 */
export function applyGamma(luma, g) {
  const out = Float32Array.from(luma)
  if (!(g > 0)) return out
  for (let i = 0; i < out.length; i++) {
    const v = out[i]
    out[i] = v > 0 ? Math.min(v, 1) ** g : 0 // NaN > 0 is false
  }
  return out
}
