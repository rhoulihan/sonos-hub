import { expect } from '@playwright/test'
import { test } from './hub.js'

// Installing the app (Settings › Display › INSTALL): what Chromium makes of the manifest, the
// icons and the service worker on a secure page (http://127.0.0.1 is one), and INSTALL's paths.
// The browser's own install dialog can't be driven, so its offer (beforeinstallprompt) is played
// by the test.

// sonos.test: the hub by a name that is not localhost, so not a secure context (as http://sonos).
const NAME = 'sonos.test'
// Full Chromium (its headless shell checks no installability), and the worker allowed.
test.use({
  channel: 'chromium',
  serviceWorkers: 'allow',
  launchOptions: { args: [`--host-resolver-rules=MAP ${NAME} 127.0.0.1`] },
})

const install = (page) =>
  page.locator('section', { has: page.getByRole('heading', { name: 'Display' }) }).locator('.key', {
    hasText: /^Install(ed)?$/,
  })
const note = (page) => page.locator('#install-note')

test('Chromium reads the manifest and finds the app installable', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('article')).not.toHaveCount(0)
  const cdp = await page.context().newCDPSession(page)
  const manifest = await cdp.send('Page.getAppManifest')
  expect(manifest.url).toMatch(/\/manifest\.webmanifest$/)
  expect(manifest.errors).toEqual([])
  expect(JSON.parse(manifest.data)).toMatchObject({ name: 'Sonos Hub', display: 'standalone' })
  const { installabilityErrors } = await cdp.send('Page.getInstallabilityErrors')
  // The test's browser profile is a private one, which Chromium won't install into: that alone.
  expect(installabilityErrors.map((e) => e.errorId)).toEqual(['in-incognito'])
})

test('the icons and the manifest are served as what they are', async ({ request }) => {
  for (const [path, type] of [
    ['/icon.svg', 'image/svg+xml'],
    ['/icon-32.png', 'image/png'],
    ['/apple-touch-icon.png', 'image/png'],
    ['/icon-maskable-512.png', 'image/png'],
    ['/manifest.webmanifest', 'application/manifest+json'],
    ['/sw.js', 'text/javascript'],
  ]) {
    const response = await request.get(path)
    expect(response.status(), path).toBe(200)
    expect(response.headers()['content-type'], path).toContain(type)
  }
})

test('a secure page registers the service worker, and the app still talks to the hub through it', async ({
  page,
  hub,
}) => {
  await page.goto('/')
  const scope = await page.evaluate(() => navigator.serviceWorker.ready.then((r) => r.scope))
  expect(scope).toBe(`${hub.url}/`)
  await page.reload() // now under the worker
  expect(await page.evaluate(() => Boolean(navigator.serviceWorker.controller))).toBe(true)
  await expect(page.getByRole('article')).toHaveCount(2)
  const patio = await hub.room('Patio')
  await page.getByRole('link', { name: 'Music' }).last().click()
  await expect(page).toHaveURL(new RegExp(`#/pick/${patio.uuid}$`))
  await expect(page.getByRole('heading', { name: 'Music' })).toBeVisible()
})

test("INSTALL with the browser's offer: the browser's dialog, then INSTALLED", async ({ page }) => {
  await page.goto('/#/settings')
  await expect(install(page)).toHaveText('Install')
  await expect(note(page)).toHaveText('Install from the browser menu') // Chromium, no offer yet
  await page.evaluate(() => {
    const offer = new Event('beforeinstallprompt', { cancelable: true })
    offer.prompt = async () => {
      window.prompted = true
    }
    offer.userChoice = Promise.resolve({ outcome: 'accepted', platform: 'web' })
    window.dispatchEvent(offer)
  })
  await expect(install(page)).toBeEnabled()
  await expect(note(page)).toHaveText('Opens as an app, no browser bars')
  await install(page).click()
  await expect(install(page)).toHaveText('Installed')
  await expect(install(page)).toBeDisabled()
  await expect(note(page)).toHaveText('Installed on this device')
  expect(await page.evaluate(() => window.prompted)).toBe(true)
})

test.describe('plain http, by a name that is not localhost (the TV)', () => {
  test.use({
    hubEnv: {
      SONOS_HUB_ALLOWED_HOSTS: NAME,
      SONOS_HUB_SECURE_URL: 'https://sonos.home.example.com',
    },
  })

  test('no service worker; INSTALL opens the secure address, at Settings', async ({ page, hub }) => {
    await page.goto(`${hub.url.replace('127.0.0.1', NAME)}/#/settings`)
    expect(await page.evaluate(() => window.isSecureContext)).toBe(false)
    expect(await page.evaluate(() => 'serviceWorker' in navigator)).toBe(false)
    await expect(install(page)).toHaveAttribute('href', 'https://sonos.home.example.com/#/settings')
    await expect(note(page)).toHaveText('Installing uses the secure address')
    await expect(page.getByRole('article')).toHaveCount(0) // Settings, and the app works
    await expect(page.getByRole('switch', { name: 'Tempo lookup' })).toBeVisible()
  })
})
