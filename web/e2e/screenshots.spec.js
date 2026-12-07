import { fileURLToPath } from 'node:url'
import { expect } from '@playwright/test'
import { test } from './hub.js'

// The README's screenshots, from a FAKE-mode hub: the placeholder home, made to look in use through
// the public API only. `npm run screenshots` writes them to docs/images (`npm run e2e` skips this).

const images = fileURLToPath(new URL('../../docs/images/', import.meta.url))
const PHONE = {
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
  isMobile: true,
  hasTouch: true,
}
const DESKTOP = { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 }

const STATIONS = ['Example FM', 'Example Jazz', 'Example Classical', 'Example News']
// The FAKE hub's queues start empty and the public API cannot fill one, so the first GET of the
// queue is answered here. Public-domain pieces, no real recordings.
const QUEUE = [
  ['Clair de lune', 'Claude Debussy', 300],
  ['Gymnopédie 1', 'Erik Satie', 195],
  ['Canon in D', 'Johann Pachelbel', 342],
  ['The Swan', 'Saint-Saëns', 186],
  ['Spring', 'Antonio Vivaldi', 208],
  ['Für Elise', 'Beethoven', 175],
  ['Nocturne Op. 9', 'Frédéric Chopin', 271],
].map(([title, artist, duration_s], index) => ({ index, title, artist, art_url: null, duration_s }))

// The page's clock, fixed: with the FAKE hub's fixed Spotify sign-in, Settings reads the same
// "reconnect by" day, never "Reconnect soon", on whatever day the shots are taken.
test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-12-07T12:00:00'))
})

/** The channel strip of the group led by `coordinator`: its tape reads "CH <n> · <rooms>". */
const card = (page, coordinator) =>
  page.getByRole('article', { name: new RegExp(`^CH \\d+ · ${coordinator}( · |$)`) })

/** The home in use: radio stations saved, music on two groups, the rooms at different volumes. */
async function liven(hub) {
  const stations = []
  for (const [i, name] of STATIONS.entries()) {
    const url = `https://example.com/stream/${i + 1}`
    stations.push(await hub.request('POST', '/api/stations', { name, url, logo_url: null }))
  }
  const rooms = Object.fromEntries(
    Object.values((await hub.state()).rooms).map((room) => [room.name, room.uuid]),
  )
  for (const [name, volume] of [['Living Room', 32], ['Den', 24], ['Kitchen', 40], ['Patio', 45]]) {
    await hub.request('POST', `/api/rooms/${rooms[name]}/volume`, { volume })
  }
  await hub.request('POST', `/api/groups/${rooms['Living Room']}/favorite`, { id: 'FV:2/1' })
  await hub.request('POST', `/api/groups/${rooms.Patio}/station`, { id: stations[0].id })
  return rooms
}

async function shoot(page, name) {
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: images + name, animations: 'disabled', caret: 'hide' })
}

/** Scroll `locator` (a section's heading) to just below the top of the page. */
async function scrollToTop(locator) {
  await locator.evaluate((element) => {
    element.scrollIntoView({ block: 'start' })
    window.scrollBy(0, -16)
  })
}

async function openSettings(page) {
  await page.getByRole('navigation').getByRole('button', { name: 'Setup', exact: true }).click()
}

async function rooms(page) {
  await page.goto('/')
  // The app's stack starts at system-ui, which a bare Linux box maps to DejaVu Sans: render as
  // Windows does (system-ui is Segoe UI there) when Segoe UI is installed, else unchanged.
  await page.addStyleTag({ content: ":root { font-family: 'Segoe UI', system-ui, sans-serif }" })
  await expect(card(page, 'Living Room')).toContainText('Morning Jazz')
  await expect(card(page, 'Patio')).toContainText('Example FM')
}

test.describe('phone', () => {
  test.use(PHONE)

  test('rooms', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await shoot(page, 'rooms-phone.png')
  })

  test('group sheet', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await card(page, 'Living Room').getByRole('button', { name: 'Group…', exact: true }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await shoot(page, 'group-sheet.png')
  })

  test('picker', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await card(page, 'Living Room').getByRole('link', { name: 'Music' }).click()
    await page.getByRole('tab', { name: 'Radio' }).click()
    const radio = page.getByRole('tabpanel', { name: 'Radio' })
    await expect(radio.getByRole('button')).toHaveCount(STATIONS.length)
    await shoot(page, 'picker.png')
  })

  test('spotify picker', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await card(page, 'Living Room').getByRole('link', { name: 'Music' }).click()
    await page.getByRole('tab', { name: 'Spotify' }).click()
    // The FAKE hub's placeholder library: no art, so each tile shows its glyph.
    const recent = page.getByRole('tabpanel', { name: 'Recent' })
    await expect(recent.getByRole('listitem')).toHaveCount(6)
    await shoot(page, 'spotify-picker.png')
  })

  test('queue', async ({ page, hub }) => {
    const { 'Living Room': living } = await liven(hub)
    let served = false
    await page.route(`**/api/groups/${living}/queue`, (route) => {
      if (route.request().method() !== 'GET' || served) return route.fallback()
      served = true
      return route.fulfill({ json: QUEUE })
    })
    await rooms(page)
    await card(page, 'Living Room').getByRole('link', { name: 'Queue' }).click()
    await expect(page.getByRole('list', { name: 'Queue' }).getByRole('listitem')).toHaveCount(
      QUEUE.length,
    )
    await shoot(page, 'queue.png')
  })

  test('settings, after Discover', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await openSettings(page)
    await page.getByRole('button', { name: 'Discover speakers', exact: true }).click()
    await expect(page.getByText('Found 4 speakers')).toBeVisible()
    await shoot(page, 'settings-discover.png')
  })

  test('settings, rooms', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await openSettings(page)
    await expect(page.getByRole('list', { name: 'Rooms' }).getByRole('listitem')).toHaveCount(4)
    await scrollToTop(page.getByRole('heading', { name: 'Rooms', exact: true }))
    await shoot(page, 'settings-rooms.png')
  })

  test('room settings', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await openSettings(page)
    await page.getByRole('button', { name: 'Settings for Patio', exact: true }).click()
    // Patio is the FAKE home's Connect:Amp, so its sheet has a line-in too.
    const sheet = page.getByRole('dialog', { name: 'Patio settings' })
    await expect(sheet.getByRole('slider', { name: 'Bass' })).toHaveAttribute('aria-valuenow', '0')
    await expect(sheet.getByRole('slider', { name: 'Source level' })).toBeVisible()
    await shoot(page, 'room-settings.png')
  })

  test('alarms', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await openSettings(page)
    // The FAKE hub's placeholder alarms.
    await expect(page.getByRole('list', { name: 'Alarms' }).getByRole('listitem')).toHaveCount(2)
    await scrollToTop(page.getByRole('heading', { name: 'Alarms', exact: true }))
    await shoot(page, 'alarms.png')
  })

  test('spotify connect', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await openSettings(page)
    const heading = page.getByRole('heading', { name: 'Spotify', exact: true })
    const spotify = page.locator('section', { has: heading })
    await expect(spotify).toContainText('Connected as Demo User')
    await spotify.getByRole('button', { name: 'Reconnect', exact: true }).click()
    await expect(spotify.getByRole('link', { name: 'Open Spotify' })).toBeVisible()
    await scrollToTop(heading)
    await shoot(page, 'spotify-connect.png')
  })
})

test.describe('desktop', () => {
  test.use(DESKTOP)

  test('rooms, the console', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    await shoot(page, 'rooms-desktop.png')
  })
})
