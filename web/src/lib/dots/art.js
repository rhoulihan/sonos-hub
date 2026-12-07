/**
 * Cover art as dots for the display: the hub's same-origin pass-through (GET /api/art) lets a
 * canvas read the pixels, which are cropped square, smoothed down to 64 × 64, stretched in
 * contrast and ordered-dithered to five brightness levels. The painter draws them over the art's
 * 32 × 32 cells at double density.
 */
import { autoContrast, ditherLevels, lumaFromRGBA } from './dither.js'

/** The art's side in dots: two to each of its 32 cells on the display. */
export const ART_SIZE = 64
/** Brightness levels an art dot can show: 0 (dark) to 4. */
export const ART_LEVELS = 5
/** How many pictures the cache keeps. */
const KEEP = 32
/** How long art that failed shows the glyph before it is tried again. */
const RETRY_MS = 5 * 60 * 1000

/**
 * Where the display loads the art at `url` from: through the hub, or as it is if it is a path on
 * the hub already (FAKE mode's covers). `//host` and `/\host` are other hosts, not paths.
 */
export const artUrl = (url) =>
  /^\/(?![/\\])/.test(url) ? url : `/api/art?u=${encodeURIComponent(url)}`

/**
 * A cache of art by URL, kept for the KEEP used last. get(url) is the art's levels (a Uint8Array
 * of 64 × 64, 0–4), null for no art or art that failed (the glyph shows), or undefined while it
 * loads. The first get of a URL starts its load. Art that failed is tried again by the first get
 * RETRY_MS after (the glyph stays while it loads); art that loaded is kept, the same array each
 * get, so the painter can tell it is the same picture.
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
 * Load the art at `url` (through the hub) as levels: resolves to 64 × 64 levels (artLevels), or
 * rejects if it can't be had (the hub gives up on a slow speaker after 5 s).
 */
export function loadArt(url, doc = document) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => {
      try {
        resolve(artLevels(img, doc))
      } catch (error) {
        reject(error)
      }
    }
    img.onerror = () => reject(new Error('no art'))
    img.src = artUrl(url)
  })
}

/**
 * The middle square of `img` as ART_SIZE × ART_SIZE levels, 0 to ART_LEVELS − 1. It is scaled
 * down with high-quality smoothing, halving while it is more than twice the size (one big step
 * would skip most of its pixels), then its luminance is stretched (autoContrast) and dithered.
 * Throws with no 2D canvas or an empty image.
 */
export function artLevels(img, doc = document) {
  const w = img.naturalWidth
  const h = img.naturalHeight
  let side = Math.min(w, h)
  if (!side) throw new Error('empty image')
  let from = { source: img, x: (w - side) / 2, y: (h - side) / 2 }
  while (side > 2 * ART_SIZE) {
    const half = Math.ceil(side / 2)
    from = { source: scaled(doc, from, side, half).canvas, x: 0, y: 0 }
    side = half
  }
  const ctx = scaled(doc, from, side, ART_SIZE)
  const { data } = ctx.getImageData(0, 0, ART_SIZE, ART_SIZE)
  return ditherLevels(autoContrast(lumaFromRGBA(data, ART_SIZE)), ART_SIZE, ART_LEVELS)
}

/** The square `side` at (from.x, from.y) of from.source, smoothed onto a new canvas `to` square. */
function scaled(doc, { source, x, y }, side, to) {
  const canvas = doc.createElement('canvas')
  canvas.width = to
  canvas.height = to
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('no canvas')
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(source, x, y, side, side, 0, 0, to, to)
  return ctx
}
