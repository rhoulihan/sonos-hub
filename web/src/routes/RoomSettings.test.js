import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { deferred, room } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import RoomSettings from './RoomSettings.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getRoomSettings: vi.fn(),
  updateRoomSettings: vi.fn(),
}))

const FLAT = {
  bass: 0,
  treble: 0,
  loudness: true,
  balance: 0,
  status_light: true,
  buttons_locked: false,
}
// As a hub that offers autoplay reads it (gateway.AUTOPLAY_VERIFIED).
const LINE_IN = {
  name: 'Audio Component',
  level: 4,
  autoplay_room_uuid: null,
  autoplay_volume: null,
  autoplay_include_linked: false,
  autoplay_stored_volume: 40,
}
// As one that doesn't yet: autoplay is not read.
const UNREAD = {
  autoplay_room_uuid: null,
  autoplay_volume: null,
  autoplay_include_linked: null,
  autoplay_stored_volume: null,
}
const ROOMS = [
  room('DEN', 'Den'),
  room('KIT', 'Kitchen', { model: 'Play:5' }),
  room('LR', 'Living Room'),
  room('PAT', 'Patio', { model: 'Connect:Amp' }),
]
const PATIO = ROOMS[3]
const DEN = ROOMS[0]
// What each room's speaker has, as the hub reads it.
let speakers

let target
let component
let closed

// jsdom has no showModal(): open and close as a browser does, with its close event.
function showModal() {
  this.open = true
}
function close() {
  if (!this.open) return
  this.open = false
  this.dispatchEvent(new Event('close'))
}

function render() {
  closed = 0
  component = mount(RoomSettings, {
    target,
    props: { rooms: ROOMS, onclose: () => (closed += 1) },
  })
  flushSync()
}

/** Let pending requests resolve and the sheet redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

async function open(room) {
  component.open(room)
  flushSync()
  await settle()
}

const dialog = () => target.querySelector('dialog')
const text = (element) => element.textContent.replace(/\s+/g, ' ').trim()
const button = (name) =>
  [...target.querySelectorAll('button')].find(
    (b) => (b.getAttribute('aria-label') ?? text(b)) === name,
  )
/** The control a <label> with this text names: by its `for`, or the one inside it. */
function control(label) {
  const tag = [...target.querySelectorAll('label')].find((l) => text(l).startsWith(label))
  if (!tag) return null
  return tag.htmlFor ? target.querySelector(`#${tag.htmlFor}`) : tag.querySelector('input')
}
const heading = (name) =>
  [...target.querySelectorAll('h2, h3')].find((h) => text(h) === name) ?? null
const alert = () => text(target.querySelector('[role="alert"]'))
const sent = () => api.updateRoomSettings.mock.calls

function slide(input, value) {
  input.value = String(value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

function release(input) {
  input.dispatchEvent(new Event('change', { bubbles: true }))
  flushSync()
}

function click(element) {
  element.click()
  flushSync()
}

function pick(select, value) {
  select.value = value
  select.dispatchEvent(new Event('change', { bubbles: true }))
  flushSync()
}

function type(input, value) {
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  HTMLDialogElement.prototype.showModal = showModal
  HTMLDialogElement.prototype.close = close
  speakers = {
    PAT: { ...FLAT, line_in: { ...LINE_IN } },
    KIT: { ...FLAT, line_in: { ...LINE_IN } },
    DEN: { ...FLAT, line_in: null },
    LR: { ...FLAT, line_in: null },
  }
  api.getRoomSettings
    .mockReset()
    .mockImplementation(async (uuid) => structuredClone(speakers[uuid]))
  api.updateRoomSettings.mockReset().mockResolvedValue(null)
})

afterEach(() => {
  if (component) unmount(component)
  component = null
  target.remove()
  delete HTMLDialogElement.prototype.showModal
  delete HTMLDialogElement.prototype.close
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('opening', () => {
  test("reads the room's settings from its speaker, Loading… until then", async () => {
    const reply = deferred()
    api.getRoomSettings.mockReturnValue(reply.promise)
    render()
    component.open(PATIO)
    flushSync()
    expect(dialog().open).toBe(true)
    expect(text(dialog().querySelector('h2'))).toBe('Patio settings')
    expect(dialog().getAttribute('aria-labelledby')).toBe(dialog().querySelector('h2').id)
    expect(text(dialog())).toContain('Loading…')
    expect(api.getRoomSettings).toHaveBeenCalledWith('PAT')

    reply.resolve({ ...FLAT, bass: -3, treble: 4, balance: -40, loudness: false, line_in: null })
    await settle()
    expect(text(dialog())).not.toContain('Loading…')
    expect(control('Bass').value).toBe('-3')
    expect(control('Treble').value).toBe('4')
    expect(control('Balance').value).toBe('-40')
    expect(control('Loudness').checked).toBe(false)
    expect(control('Status light').checked).toBe(true)
    expect(control('Lock touch controls').checked).toBe(false)
  })

  test('sliders show their value, balance as a side', async () => {
    speakers.PAT = { ...speakers.PAT, bass: 3, treble: -2, balance: -40 }
    render()
    await open(PATIO)
    const value = (label) => text(control(label).closest('.setting').querySelector('.value'))
    expect([value('Bass'), value('Treble'), value('Balance')]).toEqual(['+3', '−2', 'L 40'])
    expect(control('Balance').getAttribute('aria-valuetext')).toBe('40 to the left')
    expect([control('Bass').min, control('Bass').max]).toEqual(['-10', '10'])
    expect([control('Balance').min, control('Balance').max]).toEqual(['-100', '100'])
  })

  test('a speaker without a line-in has no Line-in section', async () => {
    render()
    await open(DEN)
    expect(heading('Sound')).not.toBeNull()
    expect(heading('Line-in')).toBeNull()
    expect(control('Source level')).toBeNull()
  })

  test("one with a line-in shows its settings; autoplay's own only once it has a room", async () => {
    render()
    await open(PATIO)
    expect(heading('Line-in')).not.toBeNull()
    expect(control('Name').value).toBe('Audio Component')
    expect(control('Source level').value).toBe('4')
    const autoplay = control('Autoplay room')
    expect(autoplay.value).toBe('')
    expect([...autoplay.options].map((o) => o.textContent)).toEqual([
      'Off',
      'Den',
      'Kitchen',
      'Living Room',
      'Patio',
    ])
    expect(control('Include grouped rooms')).toBeNull()
    expect(control('Set the volume')).toBeNull()
  })

  test("no autoplay rows while the hub doesn't offer autoplay", async () => {
    speakers.PAT.line_in = { ...LINE_IN, ...UNREAD }
    render()
    await open(PATIO)
    expect(control('Source level').value).toBe('4')
    expect(control('Autoplay room')).toBeNull()
    expect(control('Include grouped rooms')).toBeNull()
    expect(control('Set the volume')).toBeNull()
  })

  test("autoplay's room, volume and grouped rooms as the speaker has them", async () => {
    speakers.PAT.line_in = {
      ...LINE_IN,
      autoplay_room_uuid: 'LR',
      autoplay_volume: 35,
      autoplay_include_linked: true,
    }
    render()
    await open(PATIO)
    expect(control('Autoplay room').value).toBe('LR')
    expect(control('Include grouped rooms').checked).toBe(true)
    expect(control('Set the volume').checked).toBe(true)
    expect(control('Autoplay volume').value).toBe('35')
  })

  test('an autoplay room the hub no longer knows is shown as such', async () => {
    speakers.PAT.line_in = { ...LINE_IN, autoplay_room_uuid: 'RINCON_GONE' }
    render()
    await open(PATIO)
    const autoplay = control('Autoplay room')
    expect(autoplay.value).toBe('RINCON_GONE')
    expect(autoplay.selectedOptions[0].textContent).toBe('A room not found')
  })

  test('a read that fails says why, and Try again reads again', async () => {
    api.getRoomSettings.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await open(PATIO)
    expect(text(dialog())).toContain("Patio isn't responding")
    expect(control('Bass')).toBeNull()
    click(button('Try again'))
    await settle()
    expect(control('Bass').value).toBe('0')
  })

  test('a reply for a room the sheet has moved on from is not shown', async () => {
    const late = deferred()
    api.getRoomSettings.mockReturnValueOnce(late.promise)
    render()
    component.open(PATIO)
    await settle()
    click(button('Done'))
    await open(DEN)
    late.resolve({ ...FLAT, bass: 9, line_in: { ...LINE_IN } })
    await settle()
    expect(text(dialog().querySelector('h2'))).toBe('Den settings')
    expect(control('Bass').value).toBe('0')
    expect(heading('Line-in')).toBeNull()
  })

  test('Done, Escape or a tap beside the sheet closes it, and the caller is told', async () => {
    render()
    await open(PATIO)
    click(button('Done'))
    expect(dialog().open).toBe(false)
    expect(closed).toBe(1)
    await open(PATIO)
    dialog().dispatchEvent(new MouseEvent('click', { bubbles: true })) // the backdrop
    flushSync()
    expect(dialog().open).toBe(false)
    expect(closed).toBe(2)
    expect(api.getRoomSettings).toHaveBeenCalledTimes(2) // read afresh each time
  })
})

describe('changing them', () => {
  test('a slider sends at once, then the latest every 150 ms (trailing)', async () => {
    render()
    await open(PATIO)
    vi.useFakeTimers()
    const bass = control('Bass')
    slide(bass, 3)
    expect(sent()).toEqual([['PAT', { bass: 3 }]])
    slide(bass, 4)
    slide(bass, 5)
    await vi.advanceTimersByTimeAsync(149)
    expect(sent()).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(sent()).toEqual([
      ['PAT', { bass: 3 }],
      ['PAT', { bass: 5 }],
    ])
    release(bass)
    await vi.advanceTimersByTimeAsync(300)
    expect(bass.value).toBe('5')
    expect(text(bass.closest('.setting').querySelector('.value'))).toBe('+5')
  })

  test('treble, balance and the source level send their own setting', async () => {
    render()
    await open(PATIO)
    slide(control('Treble'), -6)
    slide(control('Balance'), 30)
    slide(control('Source level'), 9)
    await settle()
    expect(sent()).toEqual([
      ['PAT', { treble: -6 }],
      ['PAT', { balance: 30 }],
      ['PAT', { line_in: { level: 9 } }],
    ])
  })

  test('dragged near the centre, balance stops there; arrow keys step past it', async () => {
    render()
    await open(PATIO)
    vi.useFakeTimers()
    const balance = control('Balance')
    balance.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    slide(balance, 4)
    expect(balance.value).toBe('0')
    slide(balance, -5)
    expect(balance.value).toBe('0')
    slide(balance, 6)
    expect(balance.value).toBe('6')
    balance.dispatchEvent(new Event('pointerup', { bubbles: true }))
    await vi.advanceTimersByTimeAsync(150)
    slide(balance, 1) // a key press, not a drag
    expect(balance.value).toBe('1')
    await vi.advanceTimersByTimeAsync(150)
    expect(sent().map(([, changes]) => changes.balance)).toEqual([0, 6, 1])
  })

  test('Reset sets bass, treble and balance to flat in one request', async () => {
    speakers.PAT = { ...speakers.PAT, bass: 3, treble: -2, balance: 20 }
    render()
    await open(PATIO)
    click(button('Reset'))
    await settle()
    expect(sent()).toEqual([['PAT', { bass: 0, treble: 0, balance: 0 }]])
    expect([control('Bass'), control('Treble'), control('Balance')].map((c) => c.value)).toEqual([
      '0',
      '0',
      '0',
    ])
  })

  test.each([
    ['Loudness', { loudness: false }],
    ['Status light', { status_light: false }],
    ['Lock touch controls', { buttons_locked: true }],
  ])('%s sends at once, and waits for its answer', async (label, changes) => {
    const reply = deferred()
    api.updateRoomSettings.mockReturnValue(reply.promise)
    render()
    await open(PATIO)
    const box = control(label)
    expect(box.getAttribute('role')).toBe('switch')
    click(box)
    expect(sent()).toEqual([['PAT', changes]])
    expect(box.disabled).toBe(true)
    reply.resolve(null)
    await settle()
    expect(box.disabled).toBe(false)
    expect(box.checked).toBe(Object.values(changes)[0])
  })

  test('a change that fails says why in the sheet, and the speaker is read again', async () => {
    api.updateRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await open(PATIO)
    click(control('Loudness'))
    await settle()
    expect(alert()).toBe("Patio isn't responding")
    expect(api.getRoomSettings).toHaveBeenCalledTimes(2)
    expect(control('Loudness').checked).toBe(true) // as the speaker has it
    expect(appToast.text).toBe('') // a toast would be under the sheet

    api.updateRoomSettings.mockResolvedValue(null)
    click(control('Status light'))
    await settle()
    expect(alert()).toBe('') // the next change clears it
  })

  test('if it then cannot be read either, its values are not shown, only why', async () => {
    api.updateRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await open(PATIO)
    api.getRoomSettings.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    click(control('Loudness'))
    await settle()
    expect(control('Loudness')).toBeNull() // not the value it was asked to take
    expect(text(dialog())).toContain("Patio isn't responding. Try again")
    expect(alert()).toBe('') // said once
    api.getRoomSettings.mockImplementation(async (uuid) => structuredClone(speakers[uuid]))
    click(button('Try again'))
    await settle()
    expect(control('Loudness').checked).toBe(true)
  })

  test('a setting the speaker refuses (409) says so', async () => {
    api.updateRoomSettings.mockRejectedValue(new ApiError(409, 'not_supported'))
    render()
    await open(PATIO)
    click(control('Lock touch controls'))
    await settle()
    expect(alert()).toBe("Patio didn't accept that setting")
  })

  test('a change that fails after the sheet has closed is a toast', async () => {
    const reply = deferred()
    api.updateRoomSettings.mockReturnValue(reply.promise)
    render()
    await open(PATIO)
    click(control('Loudness'))
    click(button('Done'))
    reply.reject(new ApiError(503, 'unreachable', 'Patio'))
    await settle()
    expect(appToast.text).toBe("Patio isn't responding")
  })

  test('a value still waiting when the sheet reopens on its room, unread yet, still goes', async () => {
    const first = deferred()
    api.updateRoomSettings.mockReturnValueOnce(first.promise)
    render()
    await open(PATIO)
    const bass = control('Bass')
    slide(bass, 2) // sent; slow to answer
    slide(bass, 6) // waits for it
    click(button('Done'))
    const reading = deferred()
    api.getRoomSettings.mockReturnValueOnce(reading.promise)
    component.open(PATIO) // its settings not read yet
    await settle()
    first.resolve(null)
    await settle()
    expect(sent()).toEqual([
      ['PAT', { bass: 2 }],
      ['PAT', { bass: 6 }],
    ])
    reading.resolve({ ...speakers.PAT, bass: 6 })
    await settle()
    expect(control('Bass').value).toBe('6')
  })

  test('a value still waiting when the sheet moves to another room goes to its own', async () => {
    const first = deferred()
    api.updateRoomSettings.mockReturnValueOnce(first.promise)
    render()
    await open(PATIO)
    const bass = control('Bass')
    slide(bass, 2) // sent; slow to answer
    slide(bass, 6) // waits for it
    click(button('Done'))
    await open(DEN)
    first.resolve(null)
    await settle()
    expect(sent()).toEqual([
      ['PAT', { bass: 2 }],
      ['PAT', { bass: 6 }],
    ])
  })
})

describe('the line-in', () => {
  test('Save sends the name trimmed; an empty one is refused here', async () => {
    render()
    await open(PATIO)
    const name = control('Name')
    type(name, '   ')
    click(button('Save'))
    await settle()
    expect(sent()).toEqual([])
    expect(name.getAttribute('aria-invalid')).toBe('true')
    const problem = target.querySelector(`#${name.getAttribute('aria-describedby')}`)
    expect(text(problem)).toBe('Enter a name of 1 to 30 characters')
    expect(document.activeElement).toBe(name)

    type(name, '  Record Player ')
    expect(name.getAttribute('aria-invalid')).toBe('false')
    click(button('Save'))
    await settle()
    expect(sent()).toEqual([['PAT', { line_in: { name: 'Record Player' } }]])
    expect(text(target.querySelector('[role="status"]'))).toBe('Saved')
    expect(name.maxLength).toBe(30)
  })

  test('a name saved as the sheet reopens on its room, unread yet, is no error', async () => {
    const saving = deferred()
    api.updateRoomSettings.mockReturnValueOnce(saving.promise)
    render()
    await open(PATIO)
    type(control('Name'), 'Record Player')
    click(button('Save'))
    click(button('Done'))
    const reading = deferred()
    api.getRoomSettings.mockReturnValueOnce(reading.promise)
    component.open(PATIO) // its settings not read yet
    await settle()
    saving.resolve(null)
    await settle()
    expect(alert()).toBe('')
    reading.resolve({ ...speakers.PAT, line_in: { ...LINE_IN, name: 'Record Player' } })
    await settle()
    expect(control('Name').value).toBe('Record Player')
    expect(alert()).toBe('')
    expect(api.getRoomSettings).toHaveBeenCalledTimes(2) // on each opening, and only then
  })

  test('a name the hub refuses (422) is flagged on the field', async () => {
    api.updateRoomSettings.mockRejectedValue(
      new ApiError(422, 'http_error', null, [
        { type: 'control_characters', loc: ['body', 'line_in', 'name'] },
      ]),
    )
    render()
    await open(PATIO)
    type(control('Name'), 'Record\tPlayer')
    click(button('Save'))
    await settle()
    expect(control('Name').getAttribute('aria-invalid')).toBe('true')
    expect(text(dialog())).toContain("Names can't contain tabs or other control characters")
  })

  test('autoplay: a room sends its uuid, Off sends null', async () => {
    render()
    await open(PATIO)
    pick(control('Autoplay room'), 'LR')
    await settle()
    expect(control('Include grouped rooms').checked).toBe(false)
    pick(control('Autoplay room'), '')
    await settle()
    expect(sent()).toEqual([
      ['PAT', { line_in: { autoplay_room_uuid: 'LR' } }],
      ['PAT', { line_in: { autoplay_room_uuid: null } }],
    ])
    expect(control('Include grouped rooms')).toBeNull()
  })

  test("autoplay volume: on starts from the speaker's own, off sends null", async () => {
    speakers.PAT.line_in = { ...LINE_IN, autoplay_room_uuid: 'LR' }
    render()
    await open(PATIO)
    click(control('Set the volume'))
    await settle()
    expect(control('Autoplay volume').value).toBe('40')
    slide(control('Autoplay volume'), 30)
    click(control('Include grouped rooms'))
    await settle()
    click(control('Set the volume'))
    await settle()
    expect(sent()).toEqual([
      ['PAT', { line_in: { autoplay_volume: 40 } }],
      ['PAT', { line_in: { autoplay_volume: 30 } }],
      ['PAT', { line_in: { autoplay_include_linked: true } }],
      ['PAT', { line_in: { autoplay_volume: null } }],
    ])
    expect(control('Autoplay volume')).toBeNull()
  })
})
