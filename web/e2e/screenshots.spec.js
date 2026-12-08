import { fileURLToPath } from 'node:url'
import { expect } from '@playwright/test'
import { test } from './hub.js'

// The README's screenshots, from a FAKE-mode hub: the placeholder home, made to look in use through
// the public API only. `npm run screenshots` writes them to docs/images (`npm run e2e` skips this).
// The display is shot as reduced motion shows it, in still frames (scrolling lines at their start,
// the spectrum's bars still), so the shots are the same on every run.

const images = fileURLToPath(new URL('../../docs/images/', import.meta.url))
const PHONE = {
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
  isMobile: true,
  hasTouch: true,
}
const DESKTOP = { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 }
// The display alone, as wide as a desktop browser's console makes it: 256 dots, so every line fits.
// Its clock reads UTC, so the idle clock shows the same time wherever the shots are taken.
const DISPLAY = { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2, timezoneId: 'UTC' }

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

test.use({ reducedMotion: 'reduce' })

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

/** Ten animation frames: time for the display, which paints at most 20 times a second. */
function settle(page) {
  return page.evaluate(
    () =>
      new Promise((resolve) => {
        let n = 0
        const next = () => (++n < 10 ? requestAnimationFrame(next) : resolve())
        requestAnimationFrame(next)
      }),
  )
}

async function shoot(page, name, locator = page) {
  await page.evaluate(() => document.fonts.ready)
  await settle(page)
  await locator.screenshot({ path: images + name, animations: 'disabled', caret: 'hide' })
}

/** Scroll `locator` (a section's heading) to the top of the page, just under the display. */
async function scrollToTop(locator) {
  // The page's scroll-padding keeps it clear of the display, which is pinned on top.
  await locator.evaluate((element) => element.scrollIntoView({ block: 'start' }))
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

  test('rooms with icon keys', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    // Settings › Display › ICON KEYS, on this device; then back to Rooms.
    await openSettings(page)
    await page.getByRole('switch', { name: 'Icon keys' }).click()
    await page.getByRole('navigation').getByRole('button', { name: 'Rooms', exact: true }).click()
    await expect(card(page, 'Living Room').locator('.legend svg')).not.toHaveCount(0)
    await page.evaluate(() => document.activeElement.blur())
    await shoot(page, 'icon-keys.png')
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

  test('room controls', async ({ page, hub }) => {
    await liven(hub)
    await rooms(page)
    // Living Room's strip with CONTROLS open: a key for each room of its group, Den picked, then
    // its knobs and switches. BASS turned by a finger, so the display shows its value.
    const living = card(page, 'Living Room')
    const key = living.getByRole('button', { name: /^Room controls for / })
    await key.click()
    const panel = living.getByRole('region', { name: /^CH \d+ · / })
    await expect(living.locator('.drawer.settled')).toHaveCount(1)
    await panel.getByRole('button', { name: 'Den', exact: true }).click()
    await expect(panel.locator('.room')).toHaveText('Den')
    const bass = panel.getByRole('slider', { name: 'Bass' })
    await expect(bass).toHaveAttribute('aria-valuenow', '0')
    await scrollToTop(key)
    const box = await bass.boundingBox()
    const [x, y] = [box.x + box.width / 2, box.y + 32]
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y - 24, { steps: 3 }) // 8 px a step: +3
    await page.mouse.up()
    await expect(page.locator('.display .mirror')).toHaveText('DEN · BASS: +3')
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

test.describe('the display', () => {
  test.use(DISPLAY)

  const display = (page) => page.locator('.display')
  const mirror = (page) => page.locator('.display .mirror')

  /** Living Room's group on the display, controlled last, 1 min 23 s into its song. */
  async function nowPlaying(page, hub) {
    await page.clock.setFixedTime(new Date('2026-12-07T20:15:00Z'))
    await liven(hub)
    // FAKE mode's tempo for the placeholder song, before the clock moves on: a later push would
    // start the song's time again.
    await expect.poll(async () => (await hub.groupOf('Living Room')).bpm).toBe(120)
    await rooms(page)
    // Its group sheet, opened and closed: the group is controlled last, so the display shows it.
    await card(page, 'Living Room').getByRole('button', { name: 'Group…', exact: true }).click()
    await page.keyboard.press('Escape')
    await expect(mirror(page)).toHaveText(
      'Now playing: Morning Jazz by Example Artist in Living Room + Den + Kitchen',
    )
    await page.clock.setFixedTime(new Date('2026-12-07T20:16:23Z'))
  }

  test('now playing', async ({ page, hub }) => {
    await nowPlaying(page, hub)
    await expect(display(page)).toHaveAttribute('data-mode', 'now')
    await shoot(page, 'display-now-playing.png', display(page))
  })

  test('spectrum', async ({ page, hub }) => {
    await nowPlaying(page, hub)
    // The bars scale with the group's volume: turned up, for taller bars.
    const volume = card(page, 'Living Room').getByRole('slider', { name: /^Group volume/ })
    await volume.fill('70')
    await expect.poll(async () => (await hub.groupOf('Living Room')).group_volume).toBe(70)
    await page.getByRole('button', { name: 'Display mode', exact: true }).click()
    await expect(display(page)).toHaveAttribute('data-mode', 'spectrum')
    await page.evaluate(() => document.activeElement.blur())
    await shoot(page, 'display-spectrum.png', display(page))
  })

  test('idle: the clock', async ({ page }) => {
    // Nothing playing: the idle screens take 3 minutes each, and this one is the clock's.
    await page.clock.setFixedTime(new Date('2026-12-07T21:30:00Z'))
    await page.goto('/')
    await page.addStyleTag({ content: ":root { font-family: 'Segoe UI', system-ui, sans-serif }" })
    await expect(page.getByRole('article')).toHaveCount(2)
    await expect(display(page)).toHaveAttribute('data-layer', 'idle')
    await shoot(page, 'display-clock.png', display(page))
  })
})
