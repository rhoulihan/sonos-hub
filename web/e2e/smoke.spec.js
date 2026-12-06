import { expect } from '@playwright/test'
import { test } from './hub.js'

// The FAKE hub's placeholder home: Living Room + Den + Kitchen (led by Living Room), Patio alone.

/** The card of the group led by `coordinator`. */
const card = (page, coordinator) =>
  page.getByRole('article', { name: new RegExp(`^${coordinator}( \\+|$)`) })
const title = (page, coordinator) => card(page, coordinator).getByRole('heading')
const button = (scope, name) => scope.getByRole('button', { name, exact: true })

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('article')).not.toHaveCount(0) // the first state has arrived
})

test.describe('cards', () => {
  test('one card per group, ordered by coordinator room name', async ({ page }) => {
    await expect(page.getByRole('article')).toHaveCount(2)
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'Living Room + Den + Kitchen',
      'Patio',
    ])
    await expect(card(page, 'Patio')).toContainText('Nothing playing')
  })

  test('one column on a phone, two from 700 px wide', async ({ page }) => {
    const boxes = async () => [
      await page.getByRole('article').nth(0).boundingBox(),
      await page.getByRole('article').nth(1).boundingBox(),
    ]
    await page.setViewportSize({ width: 699, height: 900 })
    let [first, second] = await boxes()
    expect(second.x).toBe(first.x)
    expect(second.y).toBeGreaterThanOrEqual(first.y + first.height)

    await page.setViewportSize({ width: 700, height: 900 })
    ;[first, second] = await boxes()
    expect(second.y).toBe(first.y)
    expect(second.x).toBeGreaterThanOrEqual(first.x + first.width)
  })

  test('Music and Queue open the group pages', async ({ page, hub }) => {
    const patio = await hub.room('Patio')
    await card(page, 'Patio').getByRole('link', { name: 'Music' }).click()
    await expect(page).toHaveURL(new RegExp(`#/pick/${patio.uuid}$`))
    await expect(page.getByRole('heading', { name: 'Music' })).toBeVisible()
    await page.goBack()
    await card(page, 'Patio').getByRole('link', { name: 'Queue' }).click()
    await expect(page).toHaveURL(new RegExp(`#/queue/${patio.uuid}$`))
  })
})

test.describe('grouping', () => {
  test('Group… then Kitchen: Kitchen joins Patio within 2 s', async ({ page, hub }) => {
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await sheet.getByRole('checkbox', { name: 'Kitchen' }).check()
    await expect(title(page, 'Patio')).toHaveText('Patio + Kitchen', { timeout: 2000 })
    await expect(title(page, 'Living Room')).toHaveText('Living Room + Den')
    expect((await hub.groupOf('Kitchen')).room_uuids).toContain((await hub.room('Patio')).uuid)

    await button(sheet, 'Done').click()
    await expect(sheet).toBeHidden()
  })

  test('unchecking a room takes it out of the group', async ({ page }) => {
    await button(card(page, 'Living Room'), 'Group…').click()
    await page.getByRole('dialog').getByRole('checkbox', { name: 'Den' }).uncheck()
    await expect(page.getByRole('article')).toHaveCount(3)
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'Den',
      'Living Room + Kitchen',
      'Patio',
    ])
  })

  test('unchecking the coordinator: it leaves, and its sheet shows it leading alone', async ({
    page,
  }) => {
    await button(card(page, 'Living Room'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await sheet.getByRole('checkbox', { name: 'Living Room' }).click()
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'Den + Kitchen',
      'Living Room',
      'Patio',
    ])
    await expect(sheet).toBeVisible()
    expect(await sheet.evaluate((dialog) => dialog.matches(':modal'))).toBe(true)
    await expect(sheet.getByRole('checkbox', { name: 'Living Room' })).toBeChecked()
    await expect(sheet.getByRole('checkbox', { name: 'Living Room' })).toBeDisabled()
    await expect(sheet.getByRole('checkbox', { name: 'Den' })).not.toBeChecked()
    await expect(sheet.getByRole('checkbox', { name: 'Kitchen' })).not.toBeChecked()
  })

  test('quick taps are applied in order: the last one wins', async ({ page }) => {
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await sheet.getByRole('checkbox', { name: 'Kitchen' }).click()
    await sheet.getByRole('checkbox', { name: 'Den' }).click()
    await sheet.getByRole('checkbox', { name: 'Kitchen' }).click() // waits while its join runs
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'Kitchen',
      'Living Room',
      'Patio + Den',
    ])
    await expect(sheet.getByRole('checkbox', { name: 'Kitchen' })).not.toBeChecked()
    await expect(sheet.getByRole('checkbox', { name: 'Den' })).toBeChecked()
  })

  test('the sheet checks the rooms in this group and only those', async ({ page }) => {
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await expect(sheet.getByRole('checkbox', { name: 'Patio' })).toBeChecked()
    await expect(sheet.getByRole('checkbox', { name: 'Patio' })).toBeDisabled() // alone: stays
    for (const other of ['Den', 'Kitchen', 'Living Room']) {
      await expect(sheet.getByRole('checkbox', { name: other })).not.toBeChecked()
    }
    await page.keyboard.press('Escape')
    await expect(sheet).toBeHidden()
  })

  test('All rooms puts every room in one group', async ({ page }) => {
    await button(page, 'All rooms').click()
    await expect(page.getByRole('article')).toHaveCount(1)
    await expect(page.getByRole('article').getByRole('heading')).toHaveText(
      'Living Room + Den + Kitchen + Patio',
    )
  })
})

test.describe('transport and volume', () => {
  test('play and pause', async ({ page, hub }) => {
    const patio = card(page, 'Patio')
    await button(patio, 'Play').click()
    await expect(button(patio, 'Pause')).toBeVisible()
    expect((await hub.groupOf('Patio')).transport).toBe('PLAYING')
    await button(patio, 'Pause').click()
    await expect(button(patio, 'Play')).toBeVisible()
  })

  test('a station: its name shows and previous/next are off', async ({ page, hub }) => {
    const station = await hub.request('POST', '/api/stations', {
      name: 'Example FM',
      url: 'http://example.com/stream',
      logo_url: null,
    })
    const patio = await hub.room('Patio')
    await hub.request('POST', `/api/groups/${patio.uuid}/station`, { id: station.id })
    await expect(card(page, 'Patio')).toContainText('Example FM')
    await expect(button(card(page, 'Patio'), 'Next track')).toBeDisabled()
    await expect(button(card(page, 'Patio'), 'Previous track')).toBeDisabled()
    await expect(button(card(page, 'Living Room'), 'Next track')).toBeEnabled()
  })

  test('the group slider sets the group volume', async ({ page, hub }) => {
    const slider = card(page, 'Living Room').getByRole('slider', {
      name: 'Group volume, Living Room + Den + Kitchen',
    })
    await slider.fill('35')
    await expect.poll(async () => (await hub.groupOf('Den')).group_volume).toBe(35)
    await expect(slider).toHaveValue('35')
  })

  test('dragging a slider sends the value it is released at', async ({ page, hub }) => {
    const slider = card(page, 'Patio').getByRole('slider', { name: 'Group volume, Patio' })
    const box = await slider.boundingBox()
    const y = box.y + box.height / 2
    await page.mouse.move(box.x + box.width * 0.2, y)
    await page.mouse.down()
    for (let i = 1; i <= 20; i += 1) await page.mouse.move(box.x + box.width * (0.2 + i * 0.03), y)
    const released = Number(await slider.inputValue()) // what the finger shows, before it lifts
    expect(released).toBeGreaterThan(60)
    await page.mouse.up()
    await expect.poll(async () => (await hub.room('Patio')).volume).toBe(released)
    await expect(slider).toHaveValue(String(released))
  })

  test('a room slider and mute act on that room', async ({ page, hub }) => {
    const living = card(page, 'Living Room')
    await button(living, 'Rooms').click()
    await living.getByRole('slider', { name: 'Kitchen volume' }).fill('55')
    await expect.poll(async () => (await hub.room('Kitchen')).volume).toBe(55)
    expect((await hub.room('Den')).volume).toBe(20)

    const mute = living.getByRole('button', { name: 'Mute Den' })
    await mute.click()
    await expect(mute).toHaveAttribute('aria-pressed', 'true')
    expect((await hub.room('Den')).muted).toBe(true)
    await mute.click()
    await expect(mute).toHaveAttribute('aria-pressed', 'false')
  })
})

test.describe('errors', () => {
  const unreachable = (room) => ({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ error: 'unreachable', room }),
  })

  test("a speaker that doesn't answer: a toast names it", async ({ page }) => {
    await page.route('**/api/groups/*/play', (route) => route.fulfill(unreachable('Patio')))
    await button(card(page, 'Patio'), 'Play').click()
    await expect(page.getByRole('status')).toHaveText("Patio isn't responding")
  })

  test('the hub out of reach: a toast says so', async ({ page }) => {
    await page.route('**/api/party', (route) => route.abort())
    await button(page, 'All rooms').click()
    await expect(page.getByRole('status')).toHaveText("Can't reach the hub")
  })

  test('a join that fails leaves the box unchecked and says why', async ({ page }) => {
    await page.route('**/api/rooms/*/join', (route) => route.fulfill(unreachable('Kitchen')))
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    const kitchen = sheet.getByRole('checkbox', { name: 'Kitchen' })
    await kitchen.click()
    await expect(sheet).toContainText("Kitchen isn't responding")
    await expect(kitchen).not.toBeChecked()
    await expect(title(page, 'Patio')).toHaveText('Patio')
  })
})
