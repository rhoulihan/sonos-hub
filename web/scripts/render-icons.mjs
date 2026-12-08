// The app's icons as PNGs, drawn from the master, public/icon.svg (original artwork made for
// this app), by Playwright's Chromium. The PNGs are committed: after changing the master, run
//
//   npm run icons             (writes them to public/)
//   node scripts/render-icons.mjs <dir>
import { mkdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from '@playwright/test'

const web = fileURLToPath(new URL('..', import.meta.url))
const MASTER = join(web, 'public', 'icon.svg')
/** The rack's darkest panel colour, behind an icon that may not have clear corners. */
const BACKDROP = '#141516'
/** The master's rounded square: 480 of its 512 units, 16 in from each edge. */
const SQUARE = { inset: 16, size: 480, of: 512 }

/**
 * Each PNG: its file, its size, and how the master sits in it.
 * - Clear corners (no backdrop): the master as drawn, for the favicon and the manifest's icons.
 * - apple-touch-icon: iOS fills clear corners black and rounds the icon itself, so the master's
 *   rounded square fills it, on the backdrop.
 * - maskable: a launcher crops it to its own shape (a circle, a squircle), keeping at least the
 *   middle 80 %: the master at 80 % on a full-bleed backdrop.
 */
export const ICONS = [
  { file: 'icon-16.png', size: 16 },
  { file: 'icon-32.png', size: 32 },
  { file: 'apple-touch-icon.png', size: 180, backdrop: BACKDROP, fill: true },
  { file: 'icon-192.png', size: 192 },
  { file: 'icon-512.png', size: 512 },
  { file: 'icon-maskable-512.png', size: 512, backdrop: BACKDROP, scale: 0.8 },
]

/** Where the master is drawn in an icon `size` px square: its left/top and its width/height. */
function placement({ size, fill = false, scale = 1 }) {
  if (fill) {
    const drawn = (size * SQUARE.of) / SQUARE.size // the rounded square exactly `size` across
    return { at: (-SQUARE.inset * drawn) / SQUARE.of, drawn }
  }
  const drawn = size * scale
  return { at: (size - drawn) / 2, drawn }
}

/** Render every icon into `outDir`. */
export async function renderIcons(outDir) {
  mkdirSync(outDir, { recursive: true })
  const master = `data:image/svg+xml;base64,${readFileSync(MASTER).toString('base64')}`
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ deviceScaleFactor: 1 })
    for (const icon of ICONS) {
      const { at, drawn } = placement(icon)
      await page.setViewportSize({ width: icon.size, height: icon.size })
      await page.setContent(
        `<body style="margin:0;background:${icon.backdrop ?? 'transparent'}">` +
          `<img src="${master}" style="position:absolute;left:${at}px;top:${at}px;` +
          `width:${drawn}px;height:${drawn}px"></body>`,
      )
      await page.locator('img').evaluate((img) => img.decode())
      await page.screenshot({
        path: join(outDir, icon.file),
        omitBackground: !icon.backdrop,
        clip: { x: 0, y: 0, width: icon.size, height: icon.size },
      })
    }
  } finally {
    await browser.close()
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const outDir = resolve(process.argv[2] ?? join(web, 'public'))
  await renderIcons(outDir)
  console.log(`${ICONS.length} icons in ${outDir}`)
}
