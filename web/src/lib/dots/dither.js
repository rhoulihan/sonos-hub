/** Cover art as dots: a size × size luminance sample, ordered-dithered (4 × 4 Bayer). */

/** The 4 × 4 Bayer matrix, row by row: each dot's threshold rank, 0 lit first. */
export const BAYER4 = Object.freeze([0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5])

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
    for (let x = 0; x < size; x++) {
      const i = y * size + x
      dots[i] = luma[i] > (BAYER4[(y % 4) * 4 + (x % 4)] + 0.5) / 16 ? 1 : 0
    }
  }
  return dots
}
