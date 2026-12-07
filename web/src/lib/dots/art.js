/**
 * Cover art as dots for the display: the hub's same-origin pass-through (GET /api/art) lets a
 * canvas read the pixels, which are cropped square, sampled to 32 × 32 and ordered-dithered.
 */
import { ditherBayer, lumaFromRGBA } from './dither.js'

/** The art's side in dots. */
export const ART_SIZE = 32
/** How many pictures the cache keeps. */
const KEEP = 32

/** Where the hub serves the art at `url` from. */
export const artUrl = (url) => `/api/art?u=${encodeURIComponent(url)}`

/**
 * A cache of art by URL, kept for the KEEP used last. get(url) is the dots (a Uint8Array of
 * 32 × 32), null for no art or art that failed (the glyph shows; a failure is kept, so it is
 * never asked for again), or undefined while it loads. The first get of a URL starts its load.
 */
export function createArtCache({ load, max = KEEP }) {
  const kept = new Map()
  const loading = new Set()

  function put(url, dots) {
    loading.delete(url)
    kept.set(url, dots)
    while (kept.size > max) kept.delete(kept.keys().next().value)
  }

  return {
    get(url) {
      if (!url) return null
      if (kept.has(url)) {
        const dots = kept.get(url)
        kept.delete(url) // used again: the newest
        kept.set(url, dots)
        return dots
      }
      if (!loading.has(url)) {
        loading.add(url)
        Promise.resolve()
          .then(() => load(url))
          .then(
            (dots) => put(url, dots ?? null),
            () => put(url, null),
          )
      }
      return undefined
    },
  }
}

/**
 * Load the art at `url` (through the hub) and dither it: resolves to 32 × 32 dots, or rejects if
 * it can't be had (the hub gives up on a slow speaker after 5 s).
 */
export function loadArt(url, doc = document) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => {
      try {
        resolve(dither(img, doc))
      } catch (error) {
        reject(error)
      }
    }
    img.onerror = () => reject(new Error('no art'))
    img.src = artUrl(url)
  })
}

/** The middle square of `img`, sampled to 32 × 32 and dithered. */
function dither(img, doc) {
  const canvas = doc.createElement('canvas')
  canvas.width = ART_SIZE
  canvas.height = ART_SIZE
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('no canvas')
  const w = img.naturalWidth
  const h = img.naturalHeight
  const side = Math.min(w, h)
  if (!side) throw new Error('empty image')
  ctx.drawImage(img, (w - side) / 2, (h - side) / 2, side, side, 0, 0, ART_SIZE, ART_SIZE)
  const { data } = ctx.getImageData(0, 0, ART_SIZE, ART_SIZE)
  return ditherBayer(lumaFromRGBA(data, ART_SIZE), ART_SIZE)
}
