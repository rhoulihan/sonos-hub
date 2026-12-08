import { fileURLToPath } from 'node:url'
import { expect } from '@playwright/test'
import { test } from './hub.js'

// The installed app runs on an https page (Caddy in front of the hub), where a page may not load
// an http image (mixed content): http art comes through the hub's pass-through, /api/art. Here
// Playwright plays the https address, answering every request to it from the test's FAKE hub.
// The pass-through itself is tested in the hub's own tests: here it answers with an icon, so no
// test reaches the internet.

const SECURE = 'https://sonos.test'
const LOGO = 'http://logos.example.com/fm.png'
const IMAGE = fileURLToPath(new URL('../public/icon-32.png', import.meta.url))

const logo = (page) => page.getByRole('list', { name: 'Radio stations' }).locator('img')

test.beforeEach(async ({ hub }) => {
  await hub.request('POST', '/api/stations', {
    name: 'Example FM',
    url: 'http://example.com/stream',
    logo_url: LOGO,
  })
})

test('on the https app, a station logo on http comes through the hub', async ({ page, hub }) => {
  const direct = [] // requests for the logo at its own address (or upgraded to https)
  await page.route(/^https?:\/\/logos\.example\.com\//, (route) => {
    direct.push(route.request().url())
    return route.abort()
  })
  const passed = [] // the u of each /api/art request
  await page.route(`${SECURE}/**`, async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/art') {
      passed.push(url.searchParams.get('u'))
      return route.fulfill({ path: IMAGE, contentType: 'image/png' })
    }
    return route.fulfill({ response: await route.fetch({ url: hub.url + url.pathname + url.search }) })
  })

  await page.goto(`${SECURE}/#/settings`)
  expect(await page.evaluate(() => location.protocol)).toBe('https:')
  await expect(logo(page)).toHaveAttribute('src', `/api/art?u=${encodeURIComponent(LOGO)}`)
  await expect(logo(page)).toBeVisible() // loaded: no longer hidden behind the glyph
  expect(passed).toContain(LOGO)
  expect(direct).toEqual([])
})

test('on http (the TV), the logo loads from its own address, as before', async ({ page }) => {
  const direct = []
  await page.route(LOGO, (route) => {
    direct.push(route.request().url())
    return route.fulfill({ path: IMAGE, contentType: 'image/png' })
  })
  await page.goto('/#/settings')
  await expect(logo(page)).toHaveAttribute('src', LOGO)
  await expect(logo(page)).toBeVisible()
  expect(direct).toEqual([LOGO])
})
