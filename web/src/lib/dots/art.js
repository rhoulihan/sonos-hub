/**
 * Cover art as dots for the display: the hub's same-origin pass-through (GET /api/art) lets a
 * canvas read the pixels, which are cropped square, sampled to 32 × 32 and ordered-dithered.
 */
import { ditherBayer, lumaFromRGBA } from './dither.js'

/** The art's side in dots. */
export const ART_SIZE = 32
/** How many pictures the cache keeps. */
const KEEP = 32
/** How long art that failed shows the glyph before it is tried again. */
const RETRY_MS = 5 * 60 * 1000

/** Where the hub serves the art at `url` from. */
export const artUrl = (url) => `/api/art?u=${encodeURIComponent(url)}`

/**
 * A cache of art by URL, kept for the KEEP used last. get(url) is the dots (a Uint8Array of
 * 32 × 32), null for no art or art that failed (the glyph shows), or undefined while it loads.
 * The first get of a URL starts its load. Art that failed is tried again by the first get
 * RETRY_MS after (the glyph stays while it loads); art that loaded is kept.
 */
export function createArtCache({ load, max = KEEP }) {
  const kept = new Map()
  const failedAt = new Map() // url -> when its load failed (Date.now())
  const loading = new Set()

  function put(url, dots) {
    loading.delete(url)
    kept.delete(url) // the newest
    kept.set(url, dots)
    if (dots) failedAt.delete(url)
    else failedAt.set(url, Date.now())
    while (kept.size > max) {
      const oldest = kept.keys().next().value
      kept.delete(oldest)
      failedAt.delete(oldest)
    }
  }

  function start(url) {
    if (loading.has(url)) return
    loading.add(url)
    Promise.resolve()
      .then(() => load(url))
      .then(
        (dots) => put(url, dots ?? null),
        () => put(url, null),
      )
  }

  return {
    get(url) {
      if (!url) return null
      if (!kept.has(url)) {
        start(url)
        return undefined
      }
      const dots = kept.get(url)
      kept.delete(url) // used again: the newest
      kept.set(url, dots)
      if (dots === null && Date.now() - failedAt.get(url) >= RETRY_MS) start(url)
      return dots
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
