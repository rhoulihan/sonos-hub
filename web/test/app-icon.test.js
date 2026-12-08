// @vitest-environment node
import { execFileSync } from 'node:child_process'
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { compile } from 'svelte/compiler'
import { afterAll, beforeAll, describe, expect, test } from 'vitest'
import { readPng } from './png.js'

// The app as browsers install it: the web app manifest, the icons (rendered from the master,
// public/icon.svg, by scripts/render-icons.mjs), the links in index.html, and the service worker.

const web = fileURLToPath(new URL('..', import.meta.url))
const pub = join(web, 'public')
const read = (path) => readFileSync(join(web, path), 'utf8')

/** Each icon the script renders: its file and size, and whether its corners are filled. */
const ICONS = [
  ['icon-16.png', 16, 'clear'],
  ['icon-32.png', 32, 'clear'],
  ['apple-touch-icon.png', 180, 'filled'], // iOS turns clear corners black
  ['icon-192.png', 192, 'clear'],
  ['icon-512.png', 512, 'clear'],
  ['icon-maskable-512.png', 512, 'filled'], // full bleed: the launcher crops it to its own shape
]
const BACKDROP = [0x14, 0x15, 0x16, 255] // #141516

describe('the manifest', () => {
  const manifest = JSON.parse(read('public/manifest.webmanifest'))

  test('names the app, opens it at / without the browser, in the rack colours', () => {
    expect(manifest).toMatchObject({
      name: 'Sonos Hub',
      short_name: 'Sonos Hub',
      start_url: '/',
      scope: '/',
      display: 'standalone',
      background_color: '#0e0f10',
      theme_color: '#141516',
    })
  })

  test('icons 192 and 512 for any use, and a 512 that may be masked; every one there', () => {
    expect(manifest.icons).toEqual([
      { src: '/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
      { src: '/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
      { src: '/icon-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
    ])
    for (const icon of manifest.icons) {
      const png = readPng(join(pub, icon.src))
      expect(`${png.width}x${png.height}`, icon.src).toBe(icon.sizes)
    }
  })
})

describe('index.html', () => {
  const html = read('index.html')
  const tag = (pattern) => html.match(pattern)?.[0] ?? null

  test('links the manifest, and the theme colour for the bar around the app', () => {
    expect(tag(/<link rel="manifest" href="\/manifest\.webmanifest" \/>/)).not.toBeNull()
    expect(tag(/<meta name="theme-color" content="#141516" \/>/)).not.toBeNull()
  })

  test('the favicon: the master SVG, and a 32 px PNG where SVG is not drawn', () => {
    expect(html).toContain('<link rel="icon" href="/icon.svg" type="image/svg+xml" />')
    // sizes keeps a browser that draws SVG from picking the PNG instead.
    expect(html).toContain('<link rel="icon" href="/icon-32.png" type="image/png" sizes="32x32" />')
    expect(existsSync(join(pub, 'icon.svg'))).toBe(true)
  })

  test("iOS: the touch icon, and the home screen app's status bar and title", () => {
    expect(html).toContain('<link rel="apple-touch-icon" href="/apple-touch-icon.png" />')
    expect(html).toContain('<meta name="apple-mobile-web-app-capable" content="yes" />')
    expect(html).toContain('<meta name="mobile-web-app-capable" content="yes" />')
    expect(html).toContain(
      '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />',
    )
    expect(html).toContain('<meta name="apple-mobile-web-app-title" content="Sonos Hub" />')
  })
})

test("installed on an iPhone, the pinned display starts below the clear status bar", () => {
  // black-translucent: the page runs under the status bar, whose height is the top safe area.
  const { css } = compile(read('src/routes/Display.svelte'), { css: 'external' })
  const [, rule] = css.code.match(/\.display\.svelte-[\w-]+ \{([^}]*)\}/)
  expect(rule).toMatch(/padding: calc\(8px \+ env\(safe-area-inset-top\)\) 8px 10px;/)
})

describe('the service worker', () => {
  const sw = read('public/sw.js')

  test('sends every request to the network and keeps nothing', () => {
    expect(sw).toMatch(/addEventListener\('fetch'/)
    expect(sw).toMatch(/respondWith\(fetch\(event\.request\)\)/)
    expect(sw).not.toMatch(/\bcaches\b|\bcache\.|indexedDB|localStorage/)
  })
})

describe('the icons, rendered from the master by scripts/render-icons.mjs', () => {
  let out

  beforeAll(() => {
    out = mkdtempSync(join(tmpdir(), 'sonos-hub-icons-'))
    execFileSync('node', ['scripts/render-icons.mjs', out], { cwd: web, stdio: 'pipe' })
  }, 60_000)

  afterAll(() => rmSync(out, { recursive: true, force: true }))

  test('the script writes each size, and only those', () => {
    expect(readdirSync(out).sort()).toEqual(ICONS.map(([file]) => file).sort())
    for (const [file, size] of ICONS) {
      const png = readPng(join(out, file))
      expect([png.width, png.height], file).toEqual([size, size])
    }
  })

  test.each(ICONS)('%s: %i px, the corners %s; the middle opaque', (file, size, corners) => {
    const png = readPng(join(out, file))
    if (corners === 'clear') expect(png.pixel(0, 0)[3], 'top left').toBe(0)
    else expect(png.pixel(0, 0), 'top left').toEqual(BACKDROP)
    const [r, g, b, a] = png.pixel(Math.floor(size / 2), Math.floor(size / 2))
    expect(a).toBe(255)
    expect(Math.max(r, g, b)).toBeLessThan(0x80) // the display's dark well, or a dot's glow
  })

  test('the maskable icon keeps the display inside the safe zone (the middle 80 %)', () => {
    const png = readPng(join(out, 'icon-maskable-512.png'))
    // At 80 % the master's frame starts 51 px in: outside the circle of radius 205 around the
    // centre only the backdrop and the frame's corners lie.
    expect(png.pixel(40, 256)).toEqual(BACKDROP)
    expect(png.pixel(256, 40)).toEqual(BACKDROP)
  })

  test('the committed icons are the sizes the script makes', () => {
    for (const [file, size] of ICONS) {
      const png = readPng(join(pub, file))
      expect([png.width, png.height], file).toEqual([size, size])
    }
  })
})
