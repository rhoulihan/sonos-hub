import { expect } from '@playwright/test'
import { test } from './hub.js'

// The FAKE hub's placeholder home: Living Room + Den + Kitchen (led by Living Room), Patio alone.

/** The channel strip of the group led by `coordinator`: its tape reads "CH <n> · <rooms>". */
const card = (page, coordinator) =>
  page.getByRole('article', { name: new RegExp(`^CH \\d+ · ${coordinator}( · |$)`) })
const title = (page, coordinator) => card(page, coordinator).getByRole('heading')
const button = (scope, name) => scope.getByRole('button', { name, exact: true })
/** A room's key in a group sheet: pressed while the room is in the group. */
const inGroup = (sheet, name) => expect(button(sheet, name)).toHaveAttribute('aria-pressed', 'true')
const notInGroup = (sheet, name) =>
  expect(button(sheet, name)).toHaveAttribute('aria-pressed', 'false')
/** What the display says: a notice (status) or an error (alert), as a screen reader hears it. */
const said = (page) => page.locator('.display').getByRole('status')
const alerted = (page) => page.locator('.display').getByRole('alert')

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('article')).not.toHaveCount(0) // the first state has arrived
})

test.describe('cards', () => {
  test('one card per group, ordered by coordinator room name', async ({ page }) => {
    await expect(page.getByRole('article')).toHaveCount(2)
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'CH 1 · Living Room · Den · Kitchen',
      'CH 2 · Patio',
    ])
    await expect(card(page, 'Patio')).toContainText('Nothing playing')
  })

  test('a tap on a strip selects it: SEL pressed, the display on its group', async ({
    page,
  }) => {
    const sel = (coordinator) => card(page, coordinator).getByRole('button', { name: /^Select / })
    const mirror = page.locator('.display .mirror')
    await card(page, 'Patio').locator('.now').click() // its art and lines: no control there
    await expect(sel('Patio')).toHaveAttribute('aria-pressed', 'true')
    await expect(sel('Living Room')).toHaveAttribute('aria-pressed', 'false')
    await expect(mirror).toHaveText('Nothing playing in Patio')

    await title(page, 'Living Room').click() // its tape
    await expect(sel('Living Room')).toHaveAttribute('aria-pressed', 'true')
    await expect(sel('Patio')).toHaveAttribute('aria-pressed', 'false')
    await expect(mirror).not.toHaveText('Nothing playing in Patio')
  })

  test('strips stacked under 900 px; from 900 px, side by side, 300 px each', async ({ page }) => {
    const boxes = async () => [
      await page.getByRole('article').nth(0).boundingBox(),
      await page.getByRole('article').nth(1).boundingBox(),
    ]
    await page.setViewportSize({ width: 899, height: 900 })
    let [first, second] = await boxes()
    expect(second.x).toBe(first.x)
    expect(second.y).toBeGreaterThanOrEqual(first.y + first.height)

    await page.setViewportSize({ width: 900, height: 900 })
    ;[first, second] = await boxes()
    expect(second.y).toBe(first.y)
    expect([first.width, second.width]).toEqual([300, 300])
    expect(second.x).toBeGreaterThan(first.x + first.width) // a margin between them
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

test.describe('the console and the phone', () => {
  const box = (locator) => locator.boundingBox()
  /** The display's width in dots, from its canvas's shape: it is always 32 dots tall. */
  const dots = (page) =>
    page.locator('.display canvas').evaluate((c) => Math.round((32 * c.width) / c.height))
  /** How far the page is wider than the screen (0: nothing to scroll sideways). */
  const sideways = (page) =>
    page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  /**
   * Whether the display's canvas is sized for its box: it is sized again 100 ms after a resize
   * settles, and the strips under it move then. (412 and 360 px are both 128 dots wide.)
   */
  const sized = (page) =>
    page
      .locator('.display canvas')
      .evaluate((c) => Math.abs(c.width - c.getBoundingClientRect().width * devicePixelRatio) <= 1)
  const strips = async (page) => [
    await box(page.getByRole('article').nth(0)),
    await box(page.getByRole('article').nth(1)),
  ]
  const KEYS = ['Rooms', 'Music', 'Queue', 'Setup', 'Disp', 'Tap']

  /**
   * The display's key row as laid out: each key's box and legend, and how near its ink (legend
   * and LED) comes to its sides; and the dot well above the row.
   */
  const keyRow = (page) =>
    page.locator('.display').evaluate((display) => {
      const well = display.querySelector('.panel').getBoundingClientRect()
      const keys = [...display.querySelectorAll('button')].map((key) => {
        const { x, y, width, height, right } = key.getBoundingClientRect()
        // What shows: the legend (words or a symbol) and the LED; not an icon key's unseen words.
        const ink = document.createRange()
        ink.selectNodeContents(key.querySelector('.legend'))
        const parts = [ink.getBoundingClientRect()]
        const lamp = key.querySelector('.lamp')
        if (lamp) parts.push(lamp.getBoundingClientRect())
        const left = Math.min(...parts.map((r) => r.left))
        const inkRight = Math.max(...parts.map((r) => r.right))
        const margin = Math.min(left - x, right - inkRight)
        return { name: key.textContent.trim(), x, y, width, height, margin }
      })
      return { well: { x: well.x, right: well.right, bottom: well.bottom }, keys }
    })

  /**
   * One line of keys under the dots: `names` in order, the first at the well's left edge and the
   * last at its right; each a touch target its legend fits; and no sideways scroll. The keys.
   */
  async function oneRow(page, names = KEYS) {
    const { well, keys } = await keyRow(page)
    expect(keys.map((key) => key.name)).toEqual(names)
    for (const [i, key] of keys.entries()) {
      expect(key.y, `${key.name}: on the line`).toBe(keys[0].y)
      expect(key.y, `${key.name}: under the dots`).toBeGreaterThan(well.bottom)
      expect(key.width, `the ${key.name} key's width`).toBeGreaterThanOrEqual(44)
      expect(key.height, `the ${key.name} key's height`).toBeGreaterThanOrEqual(44)
      expect(key.margin, `${key.name}: its legend fits`).toBeGreaterThanOrEqual(3)
      if (i) {
        const last = keys[i - 1]
        expect(key.x, `${key.name}: clear of ${last.name}`).toBeGreaterThanOrEqual(
          last.x + last.width,
        )
      }
    }
    expect(keys[0].x).toBeCloseTo(well.x, 0) // left-justified under the display
    const last = keys[keys.length - 1]
    expect(last.x + last.width).toBeCloseTo(well.right, 0) // and right-justified
    expect(await sideways(page)).toBe(0)
    return keys
  }

  test('a 360 px phone: the display on top, 128 dots wide, its six keys on one line; strips stacked', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 360, height: 780 })
    await expect.poll(() => dots(page)).toBe(128)
    await expect.poll(() => sized(page)).toBe(true)
    const screen = await box(page.locator('.display'))
    expect([screen.x, screen.y, screen.width]).toEqual([0, 0, 360])
    const keys = await oneRow(page)
    expect(keys[0].y + keys[0].height).toBeLessThan(screen.y + screen.height) // in the display

    const [first, second] = await strips(page)
    expect(second.x).toBe(first.x)
    expect(second.y).toBeGreaterThanOrEqual(first.y + first.height)

    // Every key on the page is a touch target, and nothing makes the page scroll sideways.
    for (const key of await page.locator('main button:visible').all()) {
      const { width, height } = await box(key)
      const name = (await key.getAttribute('aria-label')) ?? (await key.textContent()).trim()
      expect(Math.min(width, height), `the ${name} key`).toBeGreaterThanOrEqual(44)
    }
    expect(await sideways(page)).toBe(0)
  })

  test('a 320 px phone: the six keys still on one line, 44 px each or more, legends inside', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 320, height: 640 })
    await expect.poll(() => sized(page)).toBe(true)
    await oneRow(page)
    // A form in the display: CANCEL and SAVE in place of DISP and TAP, on the same line.
    await button(page.getByRole('navigation'), 'Setup').click()
    await button(page.getByRole('list', { name: 'Rooms' }), 'Rename Patio').click()
    await expect(page.getByRole('textbox', { name: 'RENAME PATIO' })).toBeFocused()
    await oneRow(page, ['Rooms', 'Music', 'Queue', 'Setup', 'Cancel', 'Save'])
  })

  test('the console at 1280 px: the display across the top, 256 dots wide, its keys under it at both ends; strips side by side', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await expect.poll(() => dots(page)).toBe(256)
    const screen = await box(page.locator('.display'))
    expect([screen.x, screen.y, screen.width]).toEqual([0, 0, 1280])
    const keys = await oneRow(page)
    expect(keys.map((key) => key.width)).toEqual([88, 88, 88, 88, 88, 88])
    expect(keys[4].x - (keys[3].x + keys[3].width)).toBeGreaterThan(500) // SETUP ... DISP

    const [first, second] = await strips(page)
    expect(first.y).toBeGreaterThanOrEqual(screen.y + screen.height)
    expect(second.y).toBe(first.y)
    expect(second.x).toBeGreaterThan(first.x + first.width)
    expect(await sideways(page)).toBe(0)
  })

  test('ICON KEYS on: every key under the display shows a symbol at 320, 360 and 1280 px; this device keeps it', async ({
    page,
  }, testInfo) => {
    await button(page.getByRole('navigation'), 'Setup').click()
    const icons = page.getByRole('switch', { name: 'Icon keys' })
    await expect(icons).not.toBeChecked() // off unless this device turned it on
    await expect(icons).toHaveAccessibleDescription('Symbols instead of words on the keys')
    await icons.click()
    await expect(icons).toBeChecked()
    await button(page.getByRole('navigation'), 'Rooms').click()
    await expect(page.getByRole('article')).not.toHaveCount(0)

    /** The display's keys: each a symbol, no words on show, its name and hover text the words
     * (an icon key keeps its words, visually hidden: they name it). */
    const symbols = () =>
      page.locator('.display .keys .key').evaluateAll((keys) =>
        keys.map((key) => ({
          name: key.getAttribute('aria-label') ?? key.textContent.trim(),
          title: key.title,
          symbol: Boolean(key.querySelector('.legend svg')),
          words: key.querySelector('.legend').innerText.trim(),
        })),
      )
    const NAMES = ['Rooms', 'Music', 'Queue', 'Setup', 'Display mode', 'Tap tempo']
    for (const width of [320, 360, 1280]) {
      await page.setViewportSize({ width, height: 780 })
      await expect.poll(() => sized(page)).toBe(true)
      await oneRow(page) // one line, 44 px keys or more, each symbol inside its key
      const keys = await symbols()
      expect(keys.map((key) => key.name)).toEqual(NAMES)
      for (const name of NAMES) {
        await expect(button(page.locator('.display .keys'), name), name).toHaveCount(1) // as spoken
      }
      for (const key of keys) {
        expect(key.symbol, key.name).toBe(true)
        expect(key.words, key.name).toBe('')
        expect(key.title, key.name).not.toBe('')
      }
      // One line of symbols: each at the same height, with an LED or without.
      const tops = await page
        .locator('.display .keys .legend svg')
        .evaluateAll((svgs) => svgs.map((svg) => svg.getBoundingClientRect().top))
      expect(new Set(tops).size, `symbol tops ${tops}`).toBe(1)
      // A strip's keys too: MUTE, the play modes, GROUP…, MUSIC, QUEUE and CONTROLS.
      const strip = card(page, 'Living Room')
      const keyed = (role, name) => strip.getByRole(role, { name, exact: true }).locator('.legend svg')
      for (const name of ['Mute', 'Shuffle', 'Crossfade', 'Sleep timer', 'Group…']) {
        await expect(keyed('button', name), name).toHaveCount(1)
      }
      for (const name of ['Music', 'Queue']) await expect(keyed('link', name), name).toHaveCount(1)
      await expect(keyed('button', 'Room controls for Living Room + Den + Kitchen')).toHaveCount(1)
      await testInfo.attach(`icon keys at ${width} px`, {
        body: await page.screenshot(),
        contentType: 'image/png',
      })
    }

    // A form: CANCEL and SAVE are symbols too.
    await button(page.getByRole('navigation'), 'Setup').click()
    await button(page.getByRole('list', { name: 'Rooms' }), 'Rename Patio').click()
    await expect(page.getByRole('textbox', { name: 'RENAME PATIO' })).toBeFocused()
    const form = (await symbols()).slice(4)
    expect(form.map((key) => [key.name, key.symbol, key.words])).toEqual([
      ['Cancel', true, ''],
      ['Save', true, ''],
    ])
    await button(page.locator('.display'), 'Cancel').click()

    // A tab of symbols still names its panel: Music's sources.
    await button(page.getByRole('navigation'), 'Rooms').click()
    await card(page, 'Living Room').getByRole('link', { name: 'Music', exact: true }).click()
    await page.getByRole('tab', { name: 'Radio', exact: true }).click()
    await expect(page.getByRole('tabpanel', { name: 'Radio', exact: true })).toBeVisible()

    await button(page.getByRole('navigation'), 'Setup').click()
    await page.reload()
    await expect(page.getByRole('switch', { name: 'Icon keys' })).toBeChecked()
    await expect(button(page.getByRole('navigation'), 'Setup').locator('.legend svg')).toHaveCount(1)
    // Off again: the words are back at once.
    await page.getByRole('switch', { name: 'Icon keys' }).click()
    await expect(button(page.getByRole('navigation'), 'Setup')).toHaveText('Setup')
    await expect(button(page.getByRole('navigation'), 'Setup').locator('svg')).toHaveCount(0)
  })
})

test.describe('grouping', () => {
  test('Group… then Kitchen: Kitchen joins Patio within 2 s', async ({ page, hub }) => {
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await button(sheet, 'Kitchen').click()
    await expect(title(page, 'Patio')).toHaveText('CH 2 · Patio · Kitchen', { timeout: 2000 })
    await expect(title(page, 'Living Room')).toHaveText('CH 1 · Living Room · Den')
    await inGroup(sheet, 'Kitchen')
    expect((await hub.groupOf('Kitchen')).room_uuids).toContain((await hub.room('Patio')).uuid)

    await button(sheet, 'Done').click()
    await expect(sheet).toBeHidden()
  })

  test('unchecking a room takes it out of the group', async ({ page }) => {
    await button(card(page, 'Living Room'), 'Group…').click()
    await button(page.getByRole('dialog'), 'Den').click()
    await expect(page.getByRole('article')).toHaveCount(3)
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'CH 1 · Den',
      'CH 2 · Living Room · Kitchen',
      'CH 3 · Patio',
    ])
  })

  test('unchecking the coordinator: it leaves, and its sheet shows it leading alone', async ({
    page,
  }) => {
    await button(card(page, 'Living Room'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await button(sheet, 'Living Room').click()
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'CH 1 · Den · Kitchen',
      'CH 2 · Living Room',
      'CH 3 · Patio',
    ])
    await expect(sheet).toBeVisible()
    expect(await sheet.evaluate((dialog) => dialog.matches(':modal'))).toBe(true)
    await inGroup(sheet, 'Living Room')
    await expect(button(sheet, 'Living Room')).toBeDisabled()
    await notInGroup(sheet, 'Den')
    await notInGroup(sheet, 'Kitchen')
  })

  test('quick taps are applied in order: the last one wins', async ({ page }) => {
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await button(sheet, 'Kitchen').click()
    await button(sheet, 'Den').click()
    await button(sheet, 'Kitchen').click() // waits while its join runs
    await expect(page.getByRole('article').getByRole('heading')).toHaveText([
      'CH 1 · Kitchen',
      'CH 2 · Living Room',
      'CH 3 · Patio · Den',
    ])
    await notInGroup(sheet, 'Kitchen')
    await inGroup(sheet, 'Den')
  })

  test('the sheet presses the rooms in this group and only those', async ({ page }) => {
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await inGroup(sheet, 'Patio')
    await expect(button(sheet, 'Patio')).toBeDisabled() // alone: stays
    for (const other of ['Den', 'Kitchen', 'Living Room']) await notInGroup(sheet, other)
    await page.keyboard.press('Escape')
    await expect(sheet).toBeHidden()
  })

  test('All rooms puts every room in one group', async ({ page }) => {
    await button(page, 'All rooms').click()
    await expect(page.getByRole('article')).toHaveCount(1)
    await expect(page.getByRole('article').getByRole('heading')).toHaveText(
      'CH 1 · Living Room · Den · Kitchen · Patio',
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
    await expect(button(card(page, 'Patio'), 'Shuffle')).toBeDisabled()
    await expect(button(card(page, 'Patio'), 'Repeat off')).toBeDisabled()
    await expect(button(card(page, 'Patio'), 'Crossfade')).toBeEnabled()
    await expect(button(card(page, 'Living Room'), 'Next track')).toBeEnabled()
    await expect(button(card(page, 'Living Room'), 'Shuffle')).toBeEnabled()
  })

  test('shuffle, repeat and crossfade are set on the group', async ({ page, hub }) => {
    const living = card(page, 'Living Room')
    await button(living, 'Shuffle').click()
    await expect(button(living, 'Shuffle')).toHaveAttribute('aria-pressed', 'true')
    await expect.poll(async () => (await hub.groupOf('Den')).shuffle).toBe(true)
    await button(living, 'Repeat off').click()
    await button(living, 'Repeat all').click()
    await expect(button(living, 'Repeat one')).toBeVisible()
    await expect.poll(async () => (await hub.groupOf('Den')).repeat).toBe('one')
    expect((await hub.groupOf('Den')).shuffle).toBe(true) // repeat kept it
    await button(living, 'Crossfade').click()
    await expect(button(living, 'Crossfade')).toHaveAttribute('aria-pressed', 'true')
    await expect.poll(async () => (await hub.groupOf('Den')).crossfade).toBe(true)
    expect((await hub.groupOf('Patio')).shuffle).toBe(false) // each group has its own
  })

  test('a sleep timer shows its time left, and Turn off ends it', async ({ page, hub }) => {
    const patio = card(page, 'Patio')
    const lengths = patio.getByRole('group', { name: 'Sleep after' })
    const left = async () => (await hub.groupOf('Patio')).sleep_remaining_s
    await button(patio, 'Sleep timer').click()
    await button(lengths, '30 min').click()
    await expect(lengths).toBeHidden()
    await expect(button(patio, 'Sleep timer, 30 min left')).toBeFocused()
    await expect.poll(left).toBeGreaterThan(29 * 60)

    await button(patio, 'Sleep timer, 30 min left').click()
    await button(lengths, 'Turn off timer').click()
    await expect(button(patio, 'Sleep timer')).toBeVisible()
    await expect.poll(left).toBeNull()
  })

  test('the group slider sets the group volume', async ({ page, hub }) => {
    const slider = card(page, 'Living Room').getByRole('slider', {
      name: 'Group volume, Living Room + Den + Kitchen',
    })
    await slider.fill('35')
    await expect.poll(async () => (await hub.groupOf('Den')).group_volume).toBe(35)
    await expect(slider).toHaveValue('35')
  })

  test.describe('on a touch screen', () => {
    test.use({ hasTouch: true })

    /** One finger down at x on the box's middle line, through each x of `path`, then up. */
    async function touch(page, box, x, path = []) {
      const cdp = await page.context().newCDPSession(page)
      const y = box.y + box.height / 2
      const at = (px) => [{ x: px, y }]
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: at(x) })
      for (const px of path) {
        await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: at(px) })
      }
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
      await cdp.detach()
    }

    test('a fader moves only by its cap: a tap or a swipe on the slot sends nothing', async ({
      page,
      hub,
    }) => {
      const slider = card(page, 'Patio').getByRole('slider', { name: 'Group volume, Patio' })
      await slider.evaluate((element) => element.scrollIntoView({ block: 'center' }))
      const box = await slider.boundingBox()
      const before = (await hub.room('Patio')).volume
      await expect(slider).toHaveValue(String(before))
      const cap = box.x + 11 + (before / 100) * (box.width - 22)

      await touch(page, box, box.x + box.width - 15) // a tap near the slot's right end
      const end = box.x + box.width - 60
      await touch(page, box, end, [end - 20, end - 40]) // a swipe along the slot, off the cap
      await page.waitForTimeout(500) // the fader sends within 150 ms: time for one to have gone
      await expect(slider).toHaveValue(String(before))
      expect((await hub.room('Patio')).volume).toBe(before)

      await touch(page, box, cap, [cap + 30, cap + 60, cap + 90]) // the cap itself, dragged
      const moved = Number(await slider.inputValue())
      expect(moved).toBeGreaterThan(before + 20)
      await expect.poll(async () => (await hub.room('Patio')).volume).toBe(moved)
    })
  })

  test('with a mouse, a click anywhere on the slot sets the fader there', async ({ page, hub }) => {
    const slider = card(page, 'Patio').getByRole('slider', { name: 'Group volume, Patio' })
    await slider.evaluate((element) => element.scrollIntoView({ block: 'center' }))
    const box = await slider.boundingBox()
    await page.mouse.click(box.x + box.width * 0.9, box.y + box.height / 2)
    const set = Number(await slider.inputValue())
    expect(set).toBeGreaterThan(80)
    await expect.poll(async () => (await hub.room('Patio')).volume).toBe(set)
  })

  test('dragging a slider sends the value it is released at', async ({ page, hub }) => {
    const slider = card(page, 'Patio').getByRole('slider', { name: 'Group volume, Patio' })
    // Mid-screen: clear of the display pinned on top and the keys along the bottom on a phone.
    await slider.evaluate((element) => element.scrollIntoView({ block: 'center' }))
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

  test("a room's fader and MUTE in the group sheet act on that room", async ({ page, hub }) => {
    await button(card(page, 'Living Room'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await sheet.getByRole('slider', { name: 'Kitchen volume' }).fill('55')
    await expect.poll(async () => (await hub.room('Kitchen')).volume).toBe(55)
    expect((await hub.room('Den')).volume).toBe(20)

    const mute = button(sheet, 'Mute Den')
    await mute.click()
    await expect(mute).toHaveAttribute('aria-pressed', 'true')
    expect((await hub.room('Den')).muted).toBe(true)
    await mute.click()
    await expect(mute).toHaveAttribute('aria-pressed', 'false')
  })

  test("a strip's MUTE mutes every room in its group, and unmutes them", async ({ page, hub }) => {
    const mute = button(card(page, 'Living Room'), 'Mute')
    await mute.click()
    await expect(mute).toHaveAttribute('aria-pressed', 'true')
    for (const name of ['Living Room', 'Den', 'Kitchen']) {
      await expect.poll(async () => (await hub.room(name)).muted).toBe(true)
    }
    expect((await hub.room('Patio')).muted).toBe(false)
    await mute.click()
    await expect(mute).toHaveAttribute('aria-pressed', 'false')
    await expect.poll(async () => (await hub.room('Den')).muted).toBe(false)
  })

  test('the ladder lights with the group volume', async ({ page }) => {
    const patio = card(page, 'Patio')
    const lit = patio.locator('.seg.on')
    await expect(lit).toHaveCount(2) // 20 of 100: 2 of 12
    await patio.getByRole('slider', { name: 'Group volume, Patio' }).fill('100')
    await expect(lit).toHaveCount(12)
  })
})

test.describe('room controls', () => {
  /** A strip's CONTROLS key: "Room controls for <its rooms>". */
  const controlsKey = (strip) => strip.getByRole('button', { name: /^Room controls for / })
  /** A strip's controls, while they are drawn: a region named by its tape. */
  const controlsOf = (strip) => strip.getByRole('region', { name: /^CH \d+ · / })
  const read = (hub, room) => hub.request('GET', `/api/rooms/${room.uuid}/settings`)
  const mirror = (page) => page.locator('.display .mirror')
  /** Whether the display's canvas is sized for its box: the strips under it move when it is. */
  const sized = (page) =>
    page
      .locator('.display canvas')
      .evaluate((c) => Math.abs(c.width - c.getBoundingClientRect().width * devicePixelRatio) <= 1)

  test("CONTROLS slides a strip's room settings open under it, no dialog: they reach the room's speaker", async ({
    page,
    hub,
  }) => {
    const patio = await hub.room('Patio') // a Connect:Amp: it has a line-in
    const strip = card(page, 'Patio')
    await expect(controlsKey(strip)).toHaveAttribute('aria-expanded', 'false')
    await controlsKey(strip).click()
    await expect(controlsKey(strip)).toHaveAttribute('aria-expanded', 'true')
    const panel = controlsOf(strip)
    await expect(panel).toHaveAccessibleName('CH 2 · Patio')
    await expect(panel).toBeFocused()
    await expect(page.getByRole('dialog')).toHaveCount(0) // nothing modal: the display in sight
    const bass = panel.getByRole('slider', { name: 'Bass' })
    await expect(bass).toHaveAttribute('aria-valuenow', '0')
    await expect(panel.getByRole('button', { name: 'Den', exact: true })).toHaveCount(0) // alone

    // A knob turns from the keyboard: a step an arrow, a tenth of the range a page. The display
    // shows its value.
    await bass.focus()
    for (let i = 0; i < 4; i += 1) await bass.press('ArrowUp')
    await expect.poll(async () => (await read(hub, patio)).bass).toBe(4)
    await expect(bass).toHaveAttribute('aria-valuetext', '+4')
    await expect(mirror(page)).toHaveText('PATIO · BASS: +4')
    const balance = panel.getByRole('slider', { name: 'Balance' })
    await balance.press('PageDown')
    for (let i = 0; i < 10; i += 1) await balance.press('ArrowDown')
    await expect.poll(async () => (await read(hub, patio)).balance).toBe(-30)
    await expect(balance).toHaveAttribute('aria-valuetext', '30 to the left')

    // And under a finger: 160 px of drag cover its range, so 8 px a step of treble's 20.
    const treble = panel.getByRole('slider', { name: 'Treble' })
    const box = await treble.boundingBox()
    const [x, y] = [box.x + box.width / 2, box.y + 32]
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y - 24, { steps: 4 })
    await expect(mirror(page)).toHaveText('PATIO · TREBLE: +3')
    await page.mouse.up()
    await expect.poll(async () => (await read(hub, patio)).treble).toBe(3)

    await panel.getByRole('switch', { name: 'Loudness' }).click()
    await expect.poll(async () => (await read(hub, patio)).loudness).toBe(false)
    await expect(panel.getByRole('switch', { name: 'Loudness' })).not.toBeChecked()
    await button(panel, 'Reset').click()
    await expect
      .poll(async () => {
        const now = await read(hub, patio)
        return [now.bass, now.treble, now.balance]
      })
      .toEqual([0, 0, 0])
    await expect(bass).toHaveAttribute('aria-valuenow', '0')

    await panel.getByRole('slider', { name: 'Source level' }).fill('7')
    await expect.poll(async () => (await read(hub, patio)).line_in.level).toBe(7)
    // AUTOPLAY shows only while the hub offers it (gateway.AUTOPLAY_VERIFIED), as its read says:
    // until its Source is checked against the Sonos app, its fields are null.
    const offered = (await read(hub, patio)).line_in.autoplay_include_linked !== null
    await expect(button(panel, 'Autoplay')).toHaveCount(offered ? 1 : 0)

    // Escape closes them; focus goes back to CONTROLS.
    await bass.press('Escape')
    await expect(controlsKey(strip)).toHaveAttribute('aria-expanded', 'false')
    await expect(controlsKey(strip)).toBeFocused()
    await expect(panel).toBeHidden()
  })

  test('a grouped strip picks its room; opening another strip closes the first', async ({
    page,
    hub,
  }) => {
    const den = await hub.room('Den') // a Play:3: no line-in
    const living = card(page, 'Living Room')
    const patio = card(page, 'Patio')
    await controlsKey(patio).click()
    await expect(controlsOf(patio)).toBeVisible()

    await controlsKey(living).click()
    await expect(controlsKey(patio)).toHaveAttribute('aria-expanded', 'false')
    await expect(controlsOf(patio)).toBeHidden()
    const panel = controlsOf(living)
    const rooms = panel.getByRole('group', { name: 'Room to adjust' }).getByRole('button')
    await expect(rooms).toHaveText(['Living Room', 'Den', 'Kitchen'])
    await expect(rooms.first()).toHaveAttribute('aria-pressed', 'true')

    await button(panel, 'Den').click()
    await expect(button(panel, 'Den')).toHaveAttribute('aria-pressed', 'true')
    await expect(panel.getByRole('heading', { name: 'Line-in' })).toHaveCount(0)
    const bass = panel.getByRole('slider', { name: 'Bass' })
    await bass.press('ArrowDown')
    await expect.poll(async () => (await read(hub, den)).bass).toBe(-1)
    await expect(mirror(page)).toHaveText('DEN · BASS: −1')
    expect((await read(hub, den)).line_in).toBeNull()
    await expect(page.getByRole('dialog')).toHaveCount(0)
  })

  test('the slide: 200 ms, and none under reduced motion', async ({ page }) => {
    const drawer = card(page, 'Patio').locator('.drawer')
    const timing = () => drawer.evaluate((e) => getComputedStyle(e).transitionDuration)
    expect(await timing()).toBe('0.2s, 0.2s, 0s') // max-height, opacity; visibility at the end
    await page.emulateMedia({ reducedMotion: 'reduce' })
    expect(await timing()).toBe('0s')
    await controlsKey(card(page, 'Patio')).click()
    await expect(controlsOf(card(page, 'Patio'))).toBeVisible()
    await controlsKey(card(page, 'Patio')).click()
    await expect(controlsOf(card(page, 'Patio'))).toHaveCount(0) // closed at once
  })

  test('opening, focus goes in at once; sliding closed, no taps, and hidden as the slide ends', async ({
    page,
  }) => {
    const patio = card(page, 'Patio')
    const drawer = patio.locator('.drawer')
    const style = () =>
      drawer.evaluate((e) => [getComputedStyle(e).pointerEvents, getComputedStyle(e).visibility])
    expect(await style()).toEqual(['none', 'hidden']) // closed
    await controlsKey(patio).click()
    await expect(drawer).toBeFocused() // shown at once: the slide doesn't keep focus out
    expect(await style()).toEqual(['auto', 'visible'])
    await expect(patio.locator('.drawer.settled')).toHaveCount(1)
    await controlsKey(patio).click()
    expect((await style())[0]).toBe('none') // sliding closed: its keys and knobs take no taps
    await expect.poll(style).toEqual(['none', 'hidden'])
    await expect(controlsKey(patio)).toBeFocused()
  })

  /** Each box clear of the others, and inside `outer`. */
  function laidOut(boxes, outer, what) {
    for (const [i, b] of boxes.entries()) {
      expect(b.x, `${what} ${i}: inside`).toBeGreaterThanOrEqual(outer.x)
      expect(b.x + b.width, `${what} ${i}: inside`).toBeLessThanOrEqual(outer.x + outer.width + 0.5)
      if (!i) continue
      expect(b.x, `${what} ${i}: clear of the last`).toBeGreaterThanOrEqual(
        boxes[i - 1].x + boxes[i - 1].width,
      )
    }
  }

  for (const width of [320, 360]) {
    test(`a ${width} px phone: a grouped strip's controls fit, its keys touch targets, nothing scrolls sideways`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 700 })
      await expect.poll(() => sized(page)).toBe(true)
      const living = card(page, 'Living Room')
      await controlsKey(living).click()
      const panel = controlsOf(living)
      await expect(panel.getByRole('slider', { name: 'Bass' })).toBeVisible()
      await expect(living.locator('.drawer.settled')).toHaveCount(1) // the slide done
      const strip = await living.boundingBox()
      const keys = [controlsKey(living), ...(await panel.getByRole('button').all())]
      for (const key of keys) {
        const { width: w, height: h } = await key.boundingBox()
        const name = (await key.getAttribute('aria-label')) ?? (await key.textContent()).trim()
        expect(Math.min(w, h), `the ${name} key`).toBeGreaterThanOrEqual(44)
      }
      const knobs = await Promise.all(
        ['Bass', 'Treble', 'Balance'].map((name) =>
          panel.getByRole('slider', { name }).boundingBox(),
        ),
      )
      expect(new Set(knobs.map((b) => b.y)).size, 'the knobs on one line').toBe(1)
      laidOut(knobs, strip, 'knob')
      const switches = await Promise.all(
        (await panel.getByRole('switch').all()).map((s) => s.boundingBox()),
      )
      expect(new Set(switches.map((b) => b.y)).size, 'the switches on one line').toBe(1)
      laidOut(switches, strip, 'switch')
      const rooms = await Promise.all(
        (await panel.getByRole('group', { name: 'Room to adjust' }).getByRole('button').all()).map(
          (key) => key.boundingBox(),
        ),
      )
      laidOut(rooms, strip, 'room key')
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        ),
      ).toBe(0)
      // The open strip pushes the next one down.
      const next = await card(page, 'Patio').boundingBox()
      expect(next.y).toBeGreaterThanOrEqual(strip.y + strip.height)
    })
  }

  test('the console: an open strip grows taller, the others keep their place', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await expect.poll(() => sized(page)).toBe(true)
    const living = card(page, 'Living Room')
    /** The strips' boxes on the page (focus going into the controls may scroll it). */
    const boxes = () =>
      page.getByRole('article').evaluateAll((strips) =>
        strips.map((strip) => {
          const { x, y, width, height } = strip.getBoundingClientRect()
          return { x, y: y + window.scrollY, width, height }
        }),
      )
    const before = await boxes()
    await controlsKey(living).click()
    await expect(living.locator('.drawer.settled')).toHaveCount(1)
    const after = await boxes()
    expect(after[0].height).toBeGreaterThan(before[0].height + 200)
    expect(after[0]).toEqual({ ...before[0], height: after[0].height })
    expect(after[0].width).toBe(300)
    expect(after[1]).toEqual(before[1])
  })
})

test.describe('errors', () => {
  const unreachable = (room) => ({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ error: 'unreachable', room }),
  })

  test("a speaker that doesn't answer: the display's alert names it", async ({ page }) => {
    await page.route('**/api/groups/*/play', (route) => route.fulfill(unreachable('Patio')))
    await button(card(page, 'Patio'), 'Play').click()
    await expect(page.getByRole('alert')).toHaveText("Patio isn't responding")
    await expect(page.locator('.display')).toHaveAttribute('data-layer', 'message')
  })

  test('the hub out of reach: the display says so', async ({ page }) => {
    await page.route('**/api/party', (route) => route.abort())
    await button(page, 'All rooms').click()
    await expect(page.getByRole('alert')).toHaveText("Can't reach the hub")
  })

  test('a join that fails leaves the room out and says why, in the sheet', async ({ page }) => {
    await page.route('**/api/rooms/*/join', (route) => route.fulfill(unreachable('Kitchen')))
    await button(card(page, 'Patio'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await button(sheet, 'Kitchen').click()
    await expect(sheet.getByRole('alert')).toHaveText("Kitchen isn't responding")
    await notInGroup(sheet, 'Kitchen')
    await expect(title(page, 'Patio')).toHaveText('CH 2 · Patio')
  })

  test("a room's fader that fails says why in the sheet, over the display", async ({ page }) => {
    await page.route('**/api/rooms/*/volume', (route) => route.fulfill(unreachable('Den')))
    await button(card(page, 'Living Room'), 'Group…').click()
    const sheet = page.getByRole('dialog')
    await sheet.getByRole('slider', { name: 'Den volume' }).fill('55')
    await expect(sheet.getByRole('alert')).toHaveText("Den isn't responding")
    await expect(alerted(page)).toHaveText('') // the display, inert under the sheet, isn't used
  })
})

test.describe('the display', () => {
  const display = (page) => page.locator('.display')
  const nav = (page) => page.getByRole('navigation')
  /**
   * The art cells (as wide as the display is tall) as painted: `sun` over `sea`, the sunrise's
   * bright middle over its dark lower left (where the note glyph, shown until the art has
   * loaded, has its note head), and `sum`, all their pixels added up.
   */
  const artCells = (page) =>
    page.locator('.display canvas').evaluate((canvas) => {
      const ctx = canvas.getContext('2d')
      const side = canvas.height
      const mean = (u0, v0, u1, v1) => {
        const box = [u0 * side, v0 * side, (u1 - u0) * side, (v1 - v0) * side].map(Math.round)
        const { data } = ctx.getImageData(...box)
        let sum = 0
        for (let i = 1; i < data.length; i += 4) sum += data[i] // green: amber's brightness
        return sum / (data.length / 4)
      }
      const sun = mean(0.4, 0.42, 0.6, 0.5)
      const sea = mean(0.05, 0.8, 0.25, 0.95)
      const sum = ctx.getImageData(0, 0, side, side).data.reduce((total, v) => total + v, 0)
      return { sunOverSea: sun / Math.max(1, sea), sum }
    })

  test('DISP cycles now playing, spectrum and clock on a group; this device keeps the choice', async ({
    page,
    hub,
  }) => {
    await expect(display(page)).toHaveAttribute('data-layer', 'idle') // nothing playing
    await button(page, 'Display mode').click() // no group: no mode to change
    await expect(display(page)).toHaveAttribute('data-mode', 'now')

    const patio = await hub.room('Patio')
    await hub.request('POST', `/api/groups/${patio.uuid}/favorite`, { id: 'FV:2/1' })
    await expect(display(page)).toHaveAttribute('data-layer', 'group')
    await button(page, 'Display mode').click()
    await expect(display(page)).toHaveAttribute('data-mode', 'spectrum')
    await button(page, 'Display mode').click()
    await expect(display(page)).toHaveAttribute('data-mode', 'clock')
    await page.reload()
    await expect(display(page)).toHaveAttribute('data-mode', 'clock')
    await expect(display(page)).toHaveAttribute('data-layer', 'group')
    await button(page, 'Display mode').click()
    await expect(display(page)).toHaveAttribute('data-mode', 'now')
  })

  test('a tap on the dots is DISP while a group shows; on the idle screens it does nothing', async ({
    page,
    hub,
  }) => {
    const dots = page.locator('.display .screen')
    await expect(display(page)).toHaveAttribute('data-layer', 'idle') // nothing playing
    await dots.click()
    await expect(display(page)).toHaveAttribute('data-mode', 'now')

    const patio = await hub.room('Patio')
    await hub.request('POST', `/api/groups/${patio.uuid}/favorite`, { id: 'FV:2/1' })
    await expect(display(page)).toHaveAttribute('data-layer', 'group')
    await dots.click()
    await expect(display(page)).toHaveAttribute('data-mode', 'spectrum')
  })

  test('a message takes the display, an error until a tap on the dots puts it away', async ({
    page,
  }) => {
    await page.route('**/api/groups/*/play', (route) =>
      route.fulfill({ status: 503, json: { error: 'unreachable', room: 'Patio' } }),
    )
    await button(card(page, 'Patio'), 'Play').click()
    await expect(display(page)).toHaveAttribute('data-layer', 'message')
    await expect(page.locator('.display .mirror')).toHaveText("Patio isn't responding")
    await expect(alerted(page)).toHaveText("Patio isn't responding")

    await page.locator('.display .screen').click()
    // Back to the group just controlled: Patio, with nothing playing.
    await expect(display(page)).toHaveAttribute('data-layer', 'group')
    await expect(page.locator('.display .mirror')).toHaveText('Nothing playing in Patio')
  })

  test('pinned on top as the page scrolls, the selector keys with it, on a phone and a PC', async ({
    page,
  }) => {
    const box = async (locator) => locator.boundingBox()
    // The phone's page, then the PC's (less to scroll: the strips side by side).
    for (const [size, scrolled] of [
      [null, 100],
      [{ width: 1280, height: 600 }, 0],
    ]) {
      if (size) await page.setViewportSize(size)
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.mouse.wheel(0, 2000)
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(scrolled)
      const screen = await box(display(page))
      const keys = await box(nav(page))
      expect(screen.y).toBe(0)
      expect(keys.y).toBeGreaterThan(0)
      expect(keys.y + keys.height).toBeLessThan(screen.y + screen.height)
    }
  })

  test('a landscape phone: the display scrolls away with the page, focus has no padding', async ({
    page,
  }) => {
    const paddingTop = () =>
      page.evaluate(() => getComputedStyle(document.documentElement).scrollPaddingTop)
    expect(await paddingTop()).not.toBe('0px') // portrait: focus lands clear of the display
    await page.setViewportSize({ width: 740, height: 360 })
    await page.mouse.wheel(0, 2000)
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(300)
    const screen = await display(page).boundingBox()
    expect(screen.y + screen.height).toBeLessThan(0) // gone up with the page, its keys too
    const keys = await nav(page).evaluate((element) => element.getBoundingClientRect())
    expect(keys.bottom).toBeLessThan(0)
    expect(await paddingTop()).toBe('0px')
  })

  test("the MUSIC key opens the picker of the group the display shows", async ({ page, hub }) => {
    const patio = await hub.room('Patio')
    await expect(button(nav(page), 'Music')).toBeDisabled() // nothing playing or controlled
    await button(card(page, 'Patio'), 'Play').click() // Patio, controlled last
    await button(nav(page), 'Music').click()
    await expect(page).toHaveURL(new RegExp(`#/pick/${patio.uuid}$`))
    await expect(page.getByRole('heading', { name: 'Music' })).toBeFocused()
    await expect(page.getByText('Plays on Patio')).toBeVisible()
    await expect(button(nav(page), 'Music')).toHaveAttribute('aria-current', 'page')
  })

  test("now playing paints the cover from the hub in the art cells: FAKE mode's sunrise", async ({
    page,
    hub,
  }) => {
    const patio = await hub.room('Patio')
    await hub.request('POST', `/api/groups/${patio.uuid}/favorite`, { id: 'FV:2/1' })
    await expect(display(page)).toHaveAttribute('data-layer', 'group')
    await expect.poll(async () => (await artCells(page)).sunOverSea).toBeGreaterThan(3)
  })

  test("CONTRAST BOOST redraws this screen's art at once, and this device keeps it", async ({
    page,
    hub,
  }) => {
    const patio = await hub.room('Patio')
    await hub.request('POST', `/api/groups/${patio.uuid}/favorite`, { id: 'FV:2/1' })
    await expect.poll(async () => (await artCells(page)).sunOverSea).toBeGreaterThan(3)
    await button(nav(page), 'Setup').click()
    const boost = page.getByRole('switch', { name: 'Contrast boost' })
    await expect(boost).toBeChecked() // on unless this device turned it off
    await expect(boost).toHaveAccessibleDescription('Sharper cover art on this screen')
    const boosted = (await artCells(page)).sum
    await boost.click()
    await expect(boost).not.toBeChecked()
    // Off: the middle tones are brighter, so more light in the art cells.
    await expect.poll(async () => (await artCells(page)).sum).toBeGreaterThan(boosted)
    await page.reload()
    await expect(page.getByRole('switch', { name: 'Contrast boost' })).not.toBeChecked()
  })

  test("a strip's group sheet puts its group on the display: its select LED lights", async ({
    page,
    hub,
  }) => {
    const patio = await hub.room('Patio')
    const selected = (coordinator) => card(page, coordinator).locator('.sel .led.on')
    await expect(selected('Patio')).toHaveCount(0) // nothing playing or controlled
    await button(card(page, 'Patio'), 'Group…').click()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).toBeHidden()
    await expect(selected('Patio')).toHaveCount(1)
    await expect(selected('Living Room')).toHaveCount(0)
    await button(nav(page), 'Music').click()
    await expect(page).toHaveURL(new RegExp(`#/pick/${patio.uuid}$`))
  })

  test("what the display shows is always in its mirror; a pinned group's news is said", async ({
    page,
    hub,
  }) => {
    const patio = await hub.room('Patio')
    const mirror = page.locator('.display .mirror')
    // Shown by the rotation: mirrored, not said.
    await hub.request('POST', `/api/groups/${patio.uuid}/favorite`, { id: 'FV:2/1' })
    await expect(mirror).toHaveText('Now playing: Morning Jazz by Example Artist in Patio')
    await expect(page.getByRole('status')).toHaveText('')
    // Paused from its card: the group is pinned by the touch, and its change is news.
    await button(card(page, 'Patio'), 'Pause').click()
    await expect(page.getByRole('status')).toHaveText(
      'Paused: Morning Jazz by Example Artist in Patio',
    )
  })

  test('TAP four times on the beat: the hub takes the tapped tempo', async ({ page, hub }) => {
    const patio = await hub.room('Patio')
    await hub.request('POST', `/api/groups/${patio.uuid}/favorite`, { id: 'FV:2/1' })
    const tap = button(page, 'Tap tempo')
    await expect(tap).toBeEnabled()
    const beats = []
    page.on('request', (request) => {
      if (request.method() === 'POST' && request.url().endsWith('/beat')) beats.push(request)
    })
    // Four taps 400 ms apart; what the display says just before the fourth.
    const afterThree = await tap.evaluate(async (key) => {
      let said = ''
      for (let i = 0; i < 4; i++) {
        if (i) await new Promise((resolve) => setTimeout(resolve, 400))
        if (i === 3) said = document.querySelector('.display .mirror').textContent
        key.click()
      }
      return said
    })
    expect(afterThree).toBe('TAP TEMPO: ···') // three taps: counted, not yet a tempo
    await expect.poll(async () => (await hub.groupOf('Patio')).tempo_source).toBe('tap')
    const { bpm } = await hub.groupOf('Patio')
    expect(bpm).toBeGreaterThanOrEqual(145) // 400 ms apart, as the page's timers keep it
    expect(bpm).toBeLessThanOrEqual(155)
    expect(beats).toHaveLength(1) // sent by the fourth tap only
  })
})

test.describe('music picker', () => {
  const settings = (page) => button(page.getByRole('navigation'), 'Setup')

  test('a station added in Settings plays from Picker › Radio, then back to Rooms', async ({
    page,
    hub,
  }) => {
    await settings(page).click()
    await page.getByLabel('Name', { exact: true }).fill('Test FM')
    await page.getByLabel('Stream URL').fill('http://example.com/s')
    await button(page, 'Add station').click()
    await expect(page.getByRole('list', { name: 'Radio stations' })).toContainText('Test FM')
    expect(await hub.request('GET', '/api/stations')).toEqual([
      { id: 1, name: 'Test FM', url: 'http://example.com/s', logo_url: null },
    ])

    await button(page.getByRole('navigation'), 'Rooms').click()
    await card(page, 'Patio').getByRole('link', { name: 'Music' }).click()
    await expect(page.getByRole('heading', { name: 'Music' })).toBeFocused()
    await expect(page.getByText('Plays on Patio')).toBeVisible()
    await page.getByRole('tab', { name: 'Radio' }).click()
    await button(page.getByRole('tabpanel', { name: 'Radio' }), 'Test FM').click()

    await expect(page).toHaveURL(/#\/$/)
    await expect(card(page, 'Patio')).toContainText('Test FM')
    await expect(page.getByRole('heading', { name: 'Rooms' })).toBeFocused()
  })

  test('a favorite plays on the group the picker was opened for', async ({ page, hub }) => {
    await card(page, 'Living Room').getByRole('link', { name: 'Music' }).click()
    await expect(page.getByText('Plays on Living Room + Den + Kitchen')).toBeVisible()
    await expect(page.getByRole('tab', { name: 'Faves' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await button(page.getByRole('tabpanel', { name: 'Faves' }), 'Morning Jazz').click()
    await expect(page).toHaveURL(/#\/$/)
    await expect(card(page, 'Living Room')).toContainText('Morning Jazz')
    expect((await hub.groupOf('Den')).transport).toBe('PLAYING')
    expect((await hub.groupOf('Patio')).transport).toBe('STOPPED')
  })

  test('a slow play that fails after you left: you stay put, and the toast says why', async ({
    page,
  }) => {
    let answer
    const answered = new Promise((resolve) => (answer = resolve))
    await page.route('**/api/groups/*/favorite', async (route) => {
      await answered
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ error: 'unreachable', room: 'Living Room' }),
      })
    })
    await card(page, 'Living Room').getByRole('link', { name: 'Music' }).click()
    await button(page.getByRole('tabpanel', { name: 'Faves' }), 'Morning Jazz').click()
    await settings(page).click()
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeFocused()
    answer()
    await expect(alerted(page)).toHaveText("Living Room isn't responding")
    await expect(page).toHaveURL(/#\/settings$/)
  })

  test('on a wide screen a list is at most 760 px wide, at the left under the keys', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await card(page, 'Living Room').getByRole('link', { name: 'Music' }).click()
    const list = page.getByRole('tabpanel', { name: 'Faves' }).getByRole('list')
    await expect(list).toContainText('Morning Jazz')
    const box = await list.boundingBox()
    const keys = await page.getByRole('tablist', { name: 'Sources' }).boundingBox()
    expect(box.width).toBeLessThanOrEqual(760)
    expect(box.width).toBeGreaterThan(700)
    expect(Math.abs(box.x - keys.x)).toBeLessThanOrEqual(1)
  })

  test('a link to a group that is gone says so and links back to Rooms', async ({ page }) => {
    await page.goto('/#/pick/RINCON_000000000000001400')
    await expect(page.getByText('This group is gone')).toBeVisible()
    await page.getByRole('main').getByRole('link', { name: 'Back to Rooms' }).click()
    await expect(page.getByRole('article')).toHaveCount(2)
  })
})

test.describe('spotify picker', () => {
  // The FAKE hub is signed in to Spotify as "Demo User", with a placeholder library: playlists
  // such as Example Mix, albums such as Demo Album, and 75 liked songs (two pages).
  const spotify = async (page, coordinator) => {
    await card(page, coordinator).getByRole('link', { name: 'Music' }).click()
    await page.getByRole('tab', { name: 'Spotify' }).click()
  }
  const list = (page, name) => page.getByRole('tabpanel', { name, exact: true })
  // A tile's name is its title then its subtitle; its ⋯ button's starts "More options for".
  const tile = (scope, title) => scope.getByRole('button', { name: new RegExp(`^${title}\\b`) })

  test('a playlist plays on the group, then back to Rooms', async ({ page, hub }) => {
    await spotify(page, 'Living Room')
    await expect(list(page, 'Recent')).toContainText('Example Mix') // the first list shown
    await page.getByRole('tab', { name: 'Lists' }).click()
    await tile(list(page, 'Lists'), 'Morning Demo').click()

    await expect(page).toHaveURL(/#\/$/)
    await expect(card(page, 'Living Room')).toContainText('Morning Demo')
    expect((await hub.groupOf('Den')).transport).toBe('PLAYING')
    expect((await hub.groupOf('Patio')).transport).toBe('STOPPED')
  })

  test('a playlist played from Playlists is the first tile in Recent next time', async ({
    page,
  }) => {
    await spotify(page, 'Patio')
    await page.getByRole('tab', { name: 'Lists' }).click()
    await tile(list(page, 'Lists'), 'Road Trip Example').click() // in no Recent until now
    await expect(page).toHaveURL(/#\/$/)

    await spotify(page, 'Patio')
    const recent = list(page, 'Recent').getByRole('listitem')
    await expect(recent.first()).toContainText('Road Trip Example')
    await expect(recent.nth(1)).toContainText('Example Mix') // then what Spotify lists
  })

  test('Play next queues an album after the song playing, says so, and stays', async ({
    page,
    hub,
  }) => {
    const patio = await hub.room('Patio')
    await spotify(page, 'Patio')
    await page.getByRole('tab', { name: 'Albums' }).click()
    const albums = list(page, 'Albums')
    const more = button(albums, 'More options for Demo Album')
    await more.click()
    await button(albums.getByRole('group', { name: 'Demo Album' }), 'Play next').click()

    await expect(page.getByRole('status')).toHaveText("Added to Patio's queue")
    await expect(page).toHaveURL(/#\/pick\//)
    await expect(more).toBeFocused()
    await expect(albums.getByRole('group')).toHaveCount(0)
    const queue = await hub.request('GET', `/api/groups/${patio.uuid}/queue`)
    expect(queue.map((item) => item.title)).toEqual(['Demo Album'])
    expect((await hub.groupOf('Patio')).transport).toBe('STOPPED') // queued, not played
  })

  test('the ⋯ menu closes on a tap outside its tile, Escape, or leaving the tile', async ({
    page,
  }) => {
    await spotify(page, 'Patio')
    const recent = list(page, 'Recent')
    const menu = recent.getByRole('group', { name: 'Demo Album' })
    const more = button(recent, 'More options for Demo Album')
    await more.click()
    await expect(menu).toBeVisible()
    await page.getByText('Plays on Patio').click() // blank space
    await expect(menu).toHaveCount(0)

    await more.click()
    await page.keyboard.press('Shift+Tab') // back to ⋯, still in the row
    await page.keyboard.press('Escape')
    await expect(menu).toHaveCount(0)
    await expect(more).toBeFocused()

    await more.click()
    for (let i = 0; i < 4; i += 1) await page.keyboard.press('Tab') // on past the menu
    await expect(menu).toHaveCount(0)

    await more.click()
    await page.getByRole('tab', { name: 'Lists' }).click()
    await page.getByRole('tab', { name: 'Recent' }).click()
    await expect(menu).toHaveCount(0)
  })

  test('search finds by kind, and a result plays', async ({ page }) => {
    await spotify(page, 'Patio')
    await page.getByRole('tab', { name: 'Search' }).click()
    const search = list(page, 'Search')
    await page.getByLabel('SEARCH SPOTIFY').fill('sessions') // the display's search form
    await expect(search.getByRole('heading')).toHaveText(['Albums'])
    await tile(search, 'Placeholder Sessions').click()
    await expect(page).toHaveURL(/#\/$/)
    await expect(card(page, 'Patio')).toContainText('Placeholder Sessions')
  })

  test('Liked: Play Liked Songs first, and Load more shows the rest', async ({ page }) => {
    await spotify(page, 'Patio')
    await page.getByRole('tab', { name: 'Liked' }).click()
    const liked = list(page, 'Liked').getByRole('listitem')
    await expect(liked).toHaveCount(1 + 50)
    await expect(liked.first()).toContainText('Play Liked Songs')
    await button(list(page, 'Liked'), 'Load more').click()
    await expect(liked).toHaveCount(1 + 75)
    await expect(liked.last()).toContainText('Demo Song 75')
    await expect(button(list(page, 'Liked'), 'Load more')).toHaveCount(0)
  })

  test('signed out of Spotify: a pointer to Settings, not an error', async ({ page, hub }) => {
    await hub.request('POST', '/api/spotify/logout')
    await spotify(page, 'Living Room')
    const music = page.getByRole('tabpanel', { name: 'Spotify' })
    await expect(music).toContainText("Spotify isn't connected.")
    await expect(music.getByRole('tab')).toHaveCount(0)
    await music.getByRole('link', { name: 'Connect it in Settings' }).click()
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeFocused()
  })
})

test.describe('queue', () => {
  // The FAKE hub's queues start empty and the public API cannot fill one, so the first GET of
  // Patio's queue is answered here; everything after it goes to the hub.
  const QUEUE = [
    { index: 0, title: 'Track A', artist: 'Artist A', art_url: null },
    { index: 1, title: 'Track B', artist: 'Artist B', art_url: null },
    { index: 2, title: 'Track C', artist: null, art_url: null },
  ]

  test('Clear queue, once confirmed, empties the list', async ({ page, hub }) => {
    const patio = await hub.room('Patio')
    let served = false
    await page.route(`**/api/groups/${patio.uuid}/queue`, (route) => {
      if (route.request().method() !== 'GET' || served) return route.fallback()
      served = true
      return route.fulfill({ json: QUEUE })
    })
    await card(page, 'Patio').getByRole('link', { name: 'Queue' }).click()
    const list = page.getByRole('list', { name: 'Queue' })
    await expect(list.getByRole('listitem')).toHaveCount(3)
    await expect(list.getByRole('listitem').first()).toContainText('01')
    await expect(list.getByRole('listitem').first()).toContainText('Track A')
    await expect(list.getByRole('listitem').first()).toContainText('Artist A')
    await expect(button(list, 'Move Track A up')).toHaveCount(0) // until EDIT
    await button(page, 'Edit queue').click()
    await expect(button(list, 'Move Track A up')).toBeDisabled()
    await expect(button(list, 'Move Track C down')).toBeDisabled()

    await button(page, 'Clear queue').click()
    await button(page, 'Cancel').click()
    await expect(list.getByRole('listitem')).toHaveCount(3) // nothing asked of the hub

    const cleared = page.waitForRequest(
      (request) => request.method() === 'DELETE' && request.url().endsWith('/queue'),
    )
    await button(page, 'Clear queue').click()
    await button(page, 'Clear').click()
    await cleared
    await expect(page.getByText('The queue is empty')).toBeVisible()
    await expect(list.getByRole('listitem')).toHaveCount(0)
  })
})

test("going straight to another group's queue reads that group's queue", async ({ page, hub }) => {
  const living = await hub.room('Living Room')
  const patio = await hub.room('Patio')
  await page.goto(`/#/queue/${living.uuid}`)
  await expect(page.getByText('Living Room + Den + Kitchen', { exact: true })).toBeVisible()
  const read = page.waitForRequest((r) => r.url().endsWith(`/api/groups/${patio.uuid}/queue`))
  await page.evaluate((uuid) => (location.hash = `#/queue/${uuid}`), patio.uuid)
  await read
  await expect(page.getByText('Patio', { exact: true })).toBeVisible()
})

test.describe('settings', () => {
  const settings = (page) => button(page.getByRole('navigation'), 'Setup')

  test('Discover speakers lists what the FAKE hub finds: its placeholder home', async ({
    page,
  }) => {
    await settings(page).click()
    await button(page, 'Discover speakers').click()
    await expect(page.getByText('Found 4 speakers')).toBeVisible()
    await expect(
      page.getByRole('list', { name: 'Speakers found' }).getByRole('listitem'),
    ).toHaveText([
      'Den Play:3 · 192.168.1.22',
      'Kitchen Play:5 · 192.168.1.23',
      'Living Room Play:3 · 192.168.1.21',
      'Patio Connect:Amp · 192.168.1.24',
    ])
    await expect(button(page, 'Discover speakers')).toBeEnabled()
  })

  test('rename a room in the display: its card on Rooms shows the new name', async ({
    page,
    hub,
  }) => {
    await settings(page).click()
    const rooms = page.getByRole('list', { name: 'Rooms' })
    await button(rooms, 'Rename Patio').click()
    const field = page.getByLabel('RENAME PATIO', { exact: true }) // the display's form
    await expect(field).toBeFocused()
    await expect(field).toHaveValue('Patio')
    await field.fill('Garden')
    await button(page.locator('.display'), 'Save').click()
    await expect(said(page)).toHaveText('Renamed Patio to Garden')
    await expect(field).toBeHidden()
    await expect(button(rooms, 'Rename Garden')).toBeFocused()
    expect(await hub.room('Patio')).toBeUndefined()
    expect((await hub.room('Garden')).online).toBe(true)

    await button(page.getByRole('navigation'), 'Rooms').click()
    await expect(title(page, 'Garden')).toHaveText('CH 1 · Garden')
  })

  test('a rename that fails (the room offline): the form stays, with the name and why', async ({
    page,
    hub,
  }) => {
    await page.route('**/api/rooms/*/name', (route) =>
      route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ error: 'unreachable', room: 'Patio' }),
      }),
    )
    await settings(page).click()
    await button(page.getByRole('list', { name: 'Rooms' }), 'Rename Patio').click()
    const field = page.getByLabel('RENAME PATIO', { exact: true })
    await field.fill('Garden')
    await field.press('Enter')
    await expect(alerted(page)).toHaveText("Patio isn't responding")
    await expect(field).toBeVisible()
    await expect(field).toHaveValue('Garden')
    await expect(field).toHaveAttribute('aria-invalid', 'true')
    await expect(field).toBeFocused()
    await button(page.locator('.display'), 'Cancel').click()
    await expect(field).toBeHidden()
    expect(await hub.room('Patio')).toBeDefined()
  })

  test('pair two rooms into one stereo pair, then separate them again', async ({ page, hub }) => {
    const [living, den, kitchen] = await Promise.all(
      ['Living Room', 'Den', 'Kitchen'].map((name) => hub.room(name)),
    )
    // Living Room and Den, the FAKE home's two Play:3s, each on its own.
    await hub.request('POST', `/api/rooms/${den.uuid}/unjoin`)
    await hub.request('POST', `/api/rooms/${kitchen.uuid}/unjoin`)
    await settings(page).click()
    const rooms = page.getByRole('list', { name: 'Rooms' })
    await expect(button(rooms, 'Pair Kitchen')).toHaveCount(0) // the only Play:5
    await button(rooms, 'Pair Living Room').click()
    const panel = rooms.getByRole('group', { name: 'Pair Living Room' })
    const partner = panel.getByRole('group', { name: 'Pair with' }).getByRole('radio')
    await expect(partner).toHaveCount(1)
    await expect(partner).toBeChecked()
    await expect(partner).toBeFocused()
    await expect(panel).toContainText('The pair will be called Living Room')

    await button(panel, 'Pair').click()
    const question = 'The two speakers will become one room, named after the left speaker'
    await button(panel.getByRole('group', { name: question }), 'Pair').click()
    await expect(said(page)).toHaveText('Paired Living Room and Den')
    await expect(button(rooms, 'Rename Den')).toHaveCount(0)
    await expect(button(rooms, 'Rename Living Room')).toBeFocused()
    await expect(rooms).toContainText('Play:3 · Stereo pair · Online')
    await expect
      .poll(async () => (await hub.room('Living Room')).member_uuids)
      .toEqual([living.uuid, den.uuid])
    expect(await hub.room('Den')).toBeUndefined()

    // Renamed as one, both its speakers take the name: separated, Den gets its own back.
    await hub.request('POST', `/api/rooms/${living.uuid}/name`, { name: 'Library' })
    await button(rooms, 'Separate Library').click()
    await button(rooms, 'Separate').click()
    await expect(said(page)).toHaveText('Library is two rooms again')
    await expect(button(rooms, 'Rename Den')).toBeVisible()
    await expect(button(rooms, 'Rename Library')).toBeFocused()
    await expect.poll(async () => (await hub.room('Den'))?.member_uuids).toEqual([den.uuid])
    expect((await hub.room('Library')).stereo_pair).toBe(false)
  })

  test('Spotify: disconnect once confirmed, then connect again with the pasted address', async ({
    page,
    hub,
  }) => {
    // The FAKE hub's Open Spotify link goes straight to the address Spotify would send the browser
    // back to, where nothing answers: answered here, in place of the browser's error page.
    await page
      .context()
      .route('http://127.0.0.1:8888/**', (route) =>
        route.fulfill({ contentType: 'text/html', body: '<title>Not found</title>' }),
      )
    const connected = async () => (await hub.request('GET', '/api/spotify/status')).connected
    await settings(page).click()
    const spotify = page.locator('section', {
      has: page.getByRole('heading', { name: 'Spotify', exact: true }),
    })
    await expect(spotify).toContainText(
      /Connected as Demo User · reconnect by [A-Z][a-z]+ \d{1,2}, \d{4}/,
    )

    await button(spotify, 'Disconnect').click()
    await expect(spotify).toContainText('Disconnect Spotify?')
    await button(spotify, 'Disconnect').click()
    await expect(spotify).toContainText('Not connected')
    await expect(button(spotify, 'Connect')).toBeFocused()
    expect(await connected()).toBe(false)

    await button(spotify, 'Connect').click()
    const open = spotify.getByRole('link', { name: 'Open Spotify' })
    await expect(open).toBeFocused()
    const [tab] = await Promise.all([page.context().waitForEvent('page'), open.click()])
    await tab.waitForLoadState()
    const address = tab.url() // as copied from its address bar
    expect(address).toMatch(/^http:\/\/127\.0\.0\.1:8888\/callback\?code=/)
    await tab.close()

    const box = page.getByLabel('PASTE ADDRESS') // the display's form
    const save = button(page.locator('.display'), 'Save')
    await box.fill('not an address')
    await save.click()
    await expect(box).toHaveAttribute('aria-invalid', 'true')
    await expect(box).toBeFocused()
    await expect(alerted(page)).toContainText("That isn't the address Spotify sent you to.")
    expect(await connected()).toBe(false)

    await box.fill(address)
    await save.click()
    await expect(said(page)).toHaveText('Connected as Demo User')
    await expect(spotify).toContainText('Connected as Demo User · reconnect by')
    await expect(box).toBeHidden()
    await expect(button(spotify, 'Reconnect')).toBeFocused()
    expect(await connected()).toBe(true)
  })

  test('alarms: turn one on, add one, change it, then delete it once confirmed', async ({
    page,
    hub,
  }) => {
    const alarms = async () => {
      const reply = await hub.request('GET', '/api/alarms')
      expect(reply.unreadable).toBe(0)
      return reply.alarms
    }
    await settings(page).click()
    const list = page.getByRole('list', { name: 'Alarms' })
    // The FAKE hub's placeholder alarms: a weekday favorite, and a weekend chime that is off.
    await expect(list.getByRole('listitem')).toHaveCount(2)
    await expect(list.getByRole('listitem').first()).toContainText(
      '07:00 Living Room · Weekdays Morning Jazz · Volume 20 · 1 hour',
    )
    await expect(page.getByText('they go off even when the hub is off')).toBeVisible()

    const patio = list.getByRole('switch', { name: 'Alarm at 08:30 in Patio' })
    await expect(patio).not.toBeChecked()
    // Changed elsewhere (as in the Sonos app) since the page read it: the switch keeps that.
    const [, weekend] = await alarms()
    await hub.request('PUT', `/api/alarms/${weekend.id}`, { ...weekend, volume: 40 })
    await patio.click()
    await expect(patio).toBeChecked()
    await expect.poll(async () => (await alarms())[1].enabled).toBe(true)
    expect((await alarms())[1].volume).toBe(40)

    await button(page, 'Add alarm').click()
    const form = page.getByRole('form', { name: 'New alarm' })
    await expect(form.getByLabel('Time')).toBeFocused()
    // Each day a touch target, on a 360 px phone and on wider screens.
    for (const width of [360, 390, 412, 1024]) {
      await page.setViewportSize({ width, height: 800 })
      const days = form.getByRole('group', { name: 'Days' }).locator('[data-day]')
      for (const box of await Promise.all((await days.all()).map((d) => d.boundingBox()))) {
        expect(box.width, `a day at ${width} px`).toBeGreaterThanOrEqual(44)
      }
    }
    await form.getByLabel('Time').fill('06:15')
    await form.getByLabel('Room', { exact: true }).selectOption({ label: 'Kitchen' })
    await button(form, 'Weekends').click()
    await expect(form).toContainText('Goes off on weekends')
    await form.getByLabel('Music').selectOption({ label: 'Example Radio' })
    await form.getByLabel('Plays for').selectOption({ label: 'Until stopped' })
    await button(form, 'Add').click()
    await expect(said(page)).toHaveText('Added an alarm at 06:15')
    const edit = button(list, 'Edit the alarm at 06:15 in Kitchen')
    await expect(edit).toBeFocused()
    const kitchen = await hub.room('Kitchen')
    expect((await alarms())[0]).toEqual({
      id: 3,
      room_uuid: kitchen.uuid,
      start: '06:15',
      days: ['SA', 'SU'],
      enabled: true,
      volume: 20,
      include_linked: false,
      source: { kind: 'favorite', id: 'FV:2/2', title: 'Example Radio' },
      duration: null,
    })

    await edit.click()
    const editing = page.getByRole('form', { name: 'Edit the alarm at 06:15' })
    await expect(editing.getByLabel('Music')).toHaveValue('favorite:FV:2/2')
    await editing.getByLabel('Volume').fill('35')
    await button(editing, 'Save').click()
    await expect(said(page)).toHaveText('Saved the alarm at 06:15')
    await expect.poll(async () => (await alarms())[0].volume).toBe(35)
    await expect(list.getByRole('listitem').first()).toContainText('Volume 35')

    await button(list, 'Delete the alarm at 06:15 in Kitchen').click()
    await button(list, 'Delete').click()
    await expect(list.getByRole('listitem')).toHaveCount(2)
    expect((await alarms()).map((a) => a.id)).toEqual([1, 2])
  })

  test('TEMPO LOOKUP: off, the hub no longer looks up tempos; on again', async ({ page, hub }) => {
    await settings(page).click()
    const tempo = page.getByRole('switch', { name: 'Tempo lookup' })
    await expect(tempo).toBeChecked()
    await expect(tempo).toHaveAccessibleDescription('Sends title and artist to Deezer')
    await tempo.click()
    await expect.poll(async () => (await hub.request('GET', '/api/settings')).tempo_lookup).toBe(
      false,
    )
    await page.reload()
    await settings(page).click()
    await expect(page.getByRole('switch', { name: 'Tempo lookup' })).not.toBeChecked()
    await page.getByRole('switch', { name: 'Tempo lookup' }).click()
    await expect.poll(async () => (await hub.request('GET', '/api/settings')).tempo_lookup).toBe(
      true,
    )
  })

  test('a station URL the hub refuses is flagged on its field', async ({ page, hub }) => {
    await settings(page).click()
    await page.getByLabel('Name', { exact: true }).fill('Bad FM')
    await page.getByLabel('Stream URL').fill('ftp://example.com/s')
    await button(page, 'Add station').click()
    await expect(page.getByLabel('Stream URL')).toHaveAttribute('aria-invalid', 'true')
    await expect(page.getByLabel('Stream URL')).toBeFocused()
    await expect(page.getByText('Enter a URL that starts with http:// or https://')).toBeVisible()
    expect(await hub.request('GET', '/api/stations')).toEqual([])
  })

  test('edit a station, then delete it once confirmed', async ({ page, hub }) => {
    await hub.request('POST', '/api/stations', {
      name: 'Example FM',
      url: 'http://example.com/stream',
      logo_url: null,
    })
    await settings(page).click()
    const stations = page.getByRole('list', { name: 'Radio stations' })
    await button(stations, 'Edit Example FM').click()
    await expect(page.getByLabel('Name', { exact: true })).toBeFocused()
    await expect(page.getByLabel('Name', { exact: true })).toHaveValue('Example FM')
    await page.getByLabel('Name', { exact: true }).fill('Example FM 2')
    await page.getByLabel('Logo URL').fill('http://example.com/logo.png')
    await button(page, 'Save').click()
    await expect(stations).toContainText('Example FM 2')
    expect(await hub.request('GET', '/api/stations')).toEqual([
      {
        id: 1,
        name: 'Example FM 2',
        url: 'http://example.com/stream',
        logo_url: 'http://example.com/logo.png',
      },
    ])

    await button(stations, 'Delete Example FM 2').click()
    await button(stations, 'Delete').click()
    await expect(stations.getByRole('listitem')).toHaveCount(0)
    expect(await hub.request('GET', '/api/stations')).toEqual([])
  })
})
