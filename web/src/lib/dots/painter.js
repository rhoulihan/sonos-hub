/**
 * Paints a dot buffer onto the display's canvas: the dark dots once per size, then a pre-drawn
 * glowing sprite per lit dot (drawImage, never an arc per dot), one sprite for each of five
 * brightness levels. It paints only when some dot's level changed. A canvas with no 2D context
 * (jsdom) is never painted.
 */

/** The display is 32 dots tall. */
export const DOT_ROWS = 32
/** Brightness levels a lit dot can show. */
export const LEVELS = 5

/** Each level's opacity (level 0 is dark). */
const LEVEL_ALPHA = [0, 0.3, 0.46, 0.62, 0.8, 1]
/** A sprite's side, in dots: its glow reaches a little over the next dot. */
const SPRITE_DOTS = 1.5

/** Columns for a display `width` CSS px wide: 128 under 600 px, else min(256, floor(width / 4)). */
export const dotCols = (width) => (width < 600 ? 128 : Math.min(256, Math.floor(width / 4)))

/** A brightness (0–1) as a level: 0 dark, else 1–5. */
export const levelOf = (v) => (v > 0 ? Math.min(LEVELS, Math.ceil(v * LEVELS)) : 0)

/** '#ffb22e' as [255, 178, 46]. */
function rgb(hex) {
  const n = parseInt(String(hex).trim().replace('#', ''), 16)
  return Number.isFinite(n) ? [(n >> 16) & 255, (n >> 8) & 255, n & 255] : [255, 178, 46]
}

/**
 * A painter for `canvas`. `color` is the lit dots' colour and `well` the glass behind them (from
 * app.css's --amber and --well). resize(cssWidth, dpr) sizes the canvas for the display's width;
 * paint(buf) paints a buffer of `cols` × 32 dots and says whether it painted.
 */
export function createPainter(canvas, { color = '#ffb22e', well = '#050302' } = {}) {
  const ctx = canvas?.getContext?.('2d') ?? null
  const doc = canvas?.ownerDocument
  const [r, g, b] = rgb(color)
  const rgba = (a) => `rgba(${r},${g},${b},${a})`
  let cols = 0
  let pitch = 0 // device px a dot
  let cssPitch = 0
  let ratio = 0 // the device pixel ratio sized for
  let base = null // the dark dots
  let sprites = []
  let shown = null // the levels painted last; null: paint the next buffer whatever it holds
  let next = null

  /** A canvas w × h device px. */
  function offscreen(w, h) {
    const c = doc.createElement('canvas')
    c.width = w
    c.height = h
    return c
  }

  /** The glowing dot for level k: a hot core, the colour, and a glow fading out. */
  function sprite(k, size) {
    const c = offscreen(size, size)
    const s = c.getContext('2d')
    if (!s) return c
    const a = LEVEL_ALPHA[k]
    const mid = size / 2
    const glow = s.createRadialGradient(mid, mid, 0, mid, mid, pitch * 0.75)
    glow.addColorStop(0, `rgba(255,243,214,${a})`)
    glow.addColorStop(0.3, rgba(a))
    glow.addColorStop(0.55, rgba(a * 0.45))
    glow.addColorStop(1, rgba(0))
    s.fillStyle = glow
    s.fillRect(0, 0, size, size)
    return c
  }

  function darkDots(w, h) {
    const c = offscreen(w, h)
    const d = c.getContext('2d')
    if (!d) return c
    d.fillStyle = well
    d.fillRect(0, 0, w, h)
    d.fillStyle = rgba(0.075)
    for (let y = 0; y < DOT_ROWS; y++) {
      for (let x = 0; x < cols; x++) {
        d.beginPath()
        d.arc((x + 0.5) * pitch, (y + 0.5) * pitch, pitch * 0.32, 0, 2 * Math.PI)
        d.fill()
      }
    }
    return c
  }

  return {
    /** Columns of dots at the current size (0 before the first resize). */
    get cols() {
      return cols
    },
    /** CSS px a dot (0 before the first resize). */
    get pitch() {
      return cssPitch
    },
    /**
     * Size the canvas for a display `cssWidth` CSS px wide, at `dpr` device px a CSS px. The same
     * columns, pitch and pixel ratio as now change nothing (sizing clears the canvas).
     */
    resize(cssWidth, dpr = 1) {
      const w = Math.max(1, Math.round(cssWidth * dpr))
      if (dotCols(cssWidth) === cols && w === canvas.width && dpr === ratio) return
      ratio = dpr
      cols = dotCols(cssWidth)
      pitch = w / cols
      cssPitch = cssWidth / cols
      const h = Math.round(pitch * DOT_ROWS)
      canvas.width = w
      canvas.height = h
      canvas.style.height = `${h / dpr}px`
      shown = null
      next = new Uint8Array(cols * DOT_ROWS)
      if (!ctx) return
      const size = Math.ceil(pitch * SPRITE_DOTS)
      sprites = LEVEL_ALPHA.map((_, k) => (k ? sprite(k, size) : null))
      base = darkDots(w, h)
    },
    /** Paint `buf` if its dots differ from those painted last. Returns whether it painted. */
    paint(buf) {
      if (!ctx || !cols || buf.cols !== cols || buf.rows !== DOT_ROWS) return false
      const { data } = buf
      let changed = shown === null
      for (let i = 0; i < next.length; i++) {
        next[i] = levelOf(data[i])
        if (!changed && next[i] !== shown[i]) changed = true
      }
      if (!changed) return false
      ctx.drawImage(base, 0, 0)
      const half = (pitch * SPRITE_DOTS) / 2
      for (let i = 0; i < next.length; i++) {
        if (!next[i]) continue
        const x = Math.round(((i % cols) + 0.5) * pitch - half)
        const y = Math.round((Math.floor(i / cols) + 0.5) * pitch - half)
        ctx.drawImage(sprites[next[i]], x, y)
      }
      ;[shown, next] = [next, shown ?? new Uint8Array(next.length)]
      return true
    },
  }
}
