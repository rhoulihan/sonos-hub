/**
 * Cover art as dots for the display: the hub's same-origin pass-through (GET /api/art) lets a
 * canvas read the pixels, which are cropped square, smoothed down to 64 × 64 and stretched in
 * contrast (artLuma, kept in the cache), then ordered-dithered to five brightness levels, after a
 * gamma when this device's contrast boost is on (artLevels). The painter draws them over the
 * art's 32 × 32 cells at double density.
 */
import { applyGamma, autoContrast, ditherLevels, lumaFromRGBA } from './dither.js'
import { ART_DOTS } from './layout.js'

/** Brightness levels an art dot can show: 0 (dark) to 4. */
export const ART_LEVELS = 5
/** The contrast boost's gamma: middle tones darker, so a cover stands out from its background. */
export const ART_GAMMA = 1.8
/** How many pictures the cache keeps. */
const KEEP = 32
/** How long art that failed shows the glyph before it is tried again. */
const RETRY_MS = 5 * 60 * 1000

/** FAKE mode's covers, which the hub draws itself: /api/fake-art/<name>.png. */
const FAKE_ART = /^\/api\/fake-art\/[a-z]+\.png$/

/** The hub's pass-through (GET /api/art) for the art at `url`. */
const viaHub = (url) => `/api/art?u=${encodeURIComponent(url)}`

/**
 * Where the display loads the art at `url` from: FAKE mode's covers as they are (already the
 * hub's own), anything else through the hub's pass-through.
 */
export const artUrl = (url) => (FAKE_ART.test(url) ? url : viaHub(url))

/**
 * Where a list's <img> (Art.svelte) loads the art at `url` from, on a page served over
 * `protocol`: as it is, except http art on an https page (the installed app), which would be
 * mixed content (browsers upgrade it to https, which a speaker's :1400 doesn't serve, or block
 * it): that comes through the hub's pass-through. Art the pass-through won't fetch fails there,
 * and shows the glyph. On an http page (the TV) nothing changes.
 */
export const artSrc = (url, protocol = location.protocol) =>
  protocol === 'https:' && /^http:/i.test(url) ? viaHub(url) : url

/**
 * A cache of art by URL, kept for the KEEP used last. get(url) is what `load` gave (the art's
 * luma, from artLuma), null for no art or art that failed (the glyph shows), or undefined while
 * it loads. The first get of a URL starts its load. Art that failed is tried again by the first
 * get RETRY_MS after (the glyph stays while it loads); art that loaded is kept, the same array
 * each get, so its levels are worked out once (artLevels).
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
 * Load the art at `url` (through the hub): resolves to its 64 × 64 luma (artLuma), or rejects if
 * it can't be had (the hub gives up on a slow speaker after 5 s).
 */
export function loadArt(url, doc = document) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => {
      try {
        resolve(artLuma(img, doc))
      } catch (error) {
        reject(error)
      }
    }
    img.onerror = () => reject(new Error('no art'))
    img.src = artUrl(url)
  })
}

/**
 * The middle square of `img` as ART_DOTS × ART_DOTS luminance, 0–1, stretched (autoContrast). It
 * is scaled down with high-quality smoothing, halving while it is more than twice the size (one
 * big step would skip most of its pixels). Throws with no 2D canvas or an empty image.
 */
export function artLuma(img, doc = document) {
  const w = img.naturalWidth
  const h = img.naturalHeight
  let side = Math.min(w, h)
  if (!side) throw new Error('empty image')
  let from = { source: img, x: (w - side) / 2, y: (h - side) / 2 }
  while (side > 2 * ART_DOTS) {
    const half = Math.ceil(side / 2)
    from = { source: scaled(doc, from, side, half).canvas, x: 0, y: 0 }
    side = half
  }
  const ctx = scaled(doc, from, side, ART_DOTS)
  const { data } = ctx.getImageData(0, 0, ART_DOTS, ART_DOTS)
  return autoContrast(lumaFromRGBA(data, ART_DOTS))
}

// Each picture's levels, [boost off, boost on], worked out the first time they are asked for.
const levelsOf = new WeakMap()

/**
 * The art's levels (ART_DOTS × ART_DOTS, 0 to ART_LEVELS − 1) for `luma` (artLuma's), dithered
 * after a gamma of ART_GAMMA with the contrast `boost`, as they are without. The same array each
 * time for one picture and boost, so the painter keeps its layer and a flip of the boost costs
 * one dither. Null for no picture.
 */
export function artLevels(luma, boost) {
  if (!luma) return null
  let both = levelsOf.get(luma)
  if (!both) levelsOf.set(luma, (both = [null, null]))
  const k = boost ? 1 : 0
  both[k] ??= ditherLevels(boost ? applyGamma(luma, ART_GAMMA) : luma, ART_DOTS, ART_LEVELS)
  return both[k]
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
