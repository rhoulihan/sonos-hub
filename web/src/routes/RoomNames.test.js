import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import RoomNames from './RoomNames.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  renameRoom: vi.fn(),
  getRoomSettings: vi.fn(),
  updateRoomSettings: vi.fn(),
}))

const SETTINGS = {
  bass: 0,
  treble: 0,
  loudness: true,
  balance: 0,
  status_light: true,
  buttons_locked: false,
  line_in: null,
}

let target
let component
let live

function render(state = home({ rooms: { PAT: { model: 'Connect:Amp' } } })) {
  live = fakeLive(state)
  component = mount(RoomNames, { target, props: { live } })
  flushSync()
}

/** Let pending requests resolve and the page redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const rows = () => [...target.querySelectorAll('.rooms > li')]
const row = (name) => rows().find((li) => li.textContent.includes(name))
const button = (text) =>
  [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === text)
const labelled = (label) => target.querySelector(`[aria-label="${label}"]`)
const field = () => target.querySelector('#room-name')
const text = (element) => element.textContent.replace(/\s+/g, ' ').trim()
const toast = () => appToast.text

function click(element) {
  element.click()
  flushSync()
}

function type(value) {
  field().value = value
  field().dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

function key(element, name) {
  element.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }))
  flushSync()
}

/** Open Rename on `name`'s row, type `value` and Save. */
async function rename(name, value) {
  click(labelled(`Rename ${name}`))
  await settle()
  type(value)
  click(button('Save'))
  await settle()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  api.renameRoom.mockReset().mockResolvedValue(null)
  api.getRoomSettings.mockReset().mockResolvedValue(SETTINGS)
  // jsdom has no showModal(): open and close as a browser does, with its close event.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    this.open = false
    this.dispatchEvent(new Event('close'))
  }
})

afterEach(() => {
  if (component) unmount(component)
  component = null
  target.remove()
  delete HTMLDialogElement.prototype.showModal
  delete HTMLDialogElement.prototype.close
  vi.restoreAllMocks()
})

describe('the list', () => {
  test('every room by name, with its model and whether it is online', () => {
    render(home({ rooms: { PAT: { model: 'Connect:Amp' }, DEN: { online: false } } }))
    expect(rows().map((li) => text(li.querySelector('.room-text')))).toEqual([
      'Den Play:3 · Offline Rename it or change its settings once it is back online',
      'Kitchen Play:3 · Online',
      'Living Room Play:3 · Online',
      'Patio Connect:Amp · Online',
    ])
  })

  test('an offline room cannot be renamed or set up, and says why', () => {
    render(home({ rooms: { DEN: { online: false } } }))
    for (const name of ['Rename Den', 'Settings for Den']) {
      const button = labelled(name)
      expect(button.disabled).toBe(true)
      const reason = target.querySelector(`#${button.getAttribute('aria-describedby')}`)
      expect(reason.textContent).toBe('Rename it or change its settings once it is back online')
    }
    expect(labelled('Rename Patio').disabled).toBe(false)
    expect(labelled('Settings for Patio').disabled).toBe(false)
  })

  test('before the first state: loading; a house without rooms: a hint', () => {
    render(null)
    expect(target.textContent).toContain('Loading…')
    live.set({ rooms: {}, groups: [] })
    flushSync()
    expect(target.textContent).toContain('No rooms yet')
  })

  test('a room renamed elsewhere shows its new name', () => {
    render()
    live.set(home({ rooms: { PAT: { name: 'Garden' } } }))
    flushSync()
    expect(labelled('Rename Garden')).not.toBeNull()
  })
})

describe('renaming', () => {
  test('Rename opens a field with the name, selected; Save sends it trimmed', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    const input = field()
    expect(input.value).toBe('Patio')
    expect(document.activeElement).toBe(input)
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, 5])
    expect(target.querySelector(`label[for="${input.id}"]`).textContent).toBe('New name for Patio')
    expect(input.maxLength).toBe(30)

    type('  Garden ')
    click(button('Save'))
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Garden')
    expect(toast()).toBe('Renamed Patio to Garden')
    expect(field()).toBeNull()
    expect(document.activeElement).toBe(labelled('Rename Patio')) // the name comes with the state
  })

  test('focus stays on Rename when the new name moves the room in the list', async () => {
    render()
    await rename('Patio', 'Garden')
    expect(document.activeElement).toBe(labelled('Rename Patio'))
    live.set(home({ rooms: { PAT: { name: 'Garden' } } }))
    flushSync()
    expect(rows().map((li) => li.querySelector('.room-name').textContent)).toEqual([
      'Den',
      'Garden',
      'Kitchen',
      'Living Room',
    ])
    expect(document.activeElement).toBe(labelled('Rename Garden'))
  })

  test('focus moved on meanwhile is left where it is', async () => {
    render()
    await rename('Patio', 'Garden')
    labelled('Rename Den').focus()
    live.set(home({ rooms: { PAT: { name: 'Garden' } } }))
    flushSync()
    expect(document.activeElement).toBe(labelled('Rename Den'))
  })

  test('busy until the hub answers: another Save sends nothing more', async () => {
    const reply = deferred()
    api.renameRoom.mockReturnValue(reply.promise)
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    click(button('Save'))
    expect(button('Save').getAttribute('aria-disabled')).toBe('true')
    click(button('Save'))
    expect(api.renameRoom).toHaveBeenCalledOnce()
    reply.resolve(null)
    await settle()
    expect(field()).toBeNull()
  })

  test('Cancel or Escape closes the field, sends nothing and puts focus back', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    click(button('Cancel'))
    await settle()
    expect(field()).toBeNull()
    expect(document.activeElement).toBe(labelled('Rename Patio'))

    click(labelled('Rename Patio'))
    await settle()
    expect(field().value).toBe('Patio') // not what was typed before
    key(field(), 'Escape')
    await settle()
    expect(field()).toBeNull()
    expect(document.activeElement).toBe(labelled('Rename Patio'))
    expect(api.renameRoom).not.toHaveBeenCalled()
  })

  test('the same name: closes without asking the hub', async () => {
    render()
    await rename('Patio', ' Patio ')
    expect(api.renameRoom).not.toHaveBeenCalled()
    expect(field()).toBeNull()
  })

  test('an empty name: says what it wants, sends nothing', async () => {
    render()
    await rename('Patio', '   ')
    expect(api.renameRoom).not.toHaveBeenCalled()
    const input = field()
    expect(input.getAttribute('aria-invalid')).toBe('true')
    const problem = target.querySelector(`#${input.getAttribute('aria-describedby')}`)
    expect(problem.textContent).toBe('Enter a name of 1 to 30 characters')
    expect(document.activeElement).toBe(input)
    type('Garden')
    expect(input.getAttribute('aria-invalid')).toBe('false') // typing clears it
  })

  test('only one room at a time: Rename on another moves the field there', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    click(labelled('Rename Den'))
    await settle()
    expect(target.querySelectorAll('input').length).toBe(1)
    expect(field().value).toBe('Den')
  })
})

describe('a name another room has', () => {
  test('asks first; Cancel goes back to the field, Rename anyway sends it', async () => {
    render()
    await rename('Patio', 'Kitchen')
    expect(api.renameRoom).not.toHaveBeenCalled()
    const ask = target.querySelector('[role="group"]')
    expect(ask.getAttribute('aria-label')).toBe('Kitchen already exists — rename anyway?')
    expect(ask.textContent).toContain('Kitchen already exists — rename anyway?')
    expect(document.activeElement).toBe(button('Cancel'))

    click(button('Cancel'))
    await settle()
    expect(target.querySelector('[role="group"]')).toBeNull()
    expect(document.activeElement).toBe(field())
    expect(field().value).toBe('Kitchen')

    click(button('Save'))
    await settle()
    click(button('Rename anyway'))
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Kitchen')
    expect(toast()).toBe('Renamed Patio to Kitchen')
  })

  test('whatever its case', async () => {
    render()
    await rename('Patio', 'living room')
    expect(target.querySelector('[role="group"]').getAttribute('aria-label')).toBe(
      'Living Room already exists — rename anyway?',
    )
  })

  test('typing another name drops the question; Escape on it goes back', async () => {
    render()
    await rename('Patio', 'Den')
    key(button('Rename anyway'), 'Escape')
    await settle()
    expect(target.querySelector('[role="group"]')).toBeNull()
    expect(document.activeElement).toBe(field())
    click(button('Save'))
    await settle()
    type('Garden')
    expect(target.querySelector('[role="group"]')).toBeNull()
    click(button('Save'))
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Garden')
  })

  test("a room's own name in another case is no clash", async () => {
    render()
    await rename('Patio', 'PATIO')
    expect(target.querySelector('[role="group"]')).toBeNull()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'PATIO')
  })
})

describe('when the hub says no', () => {
  test("a room that isn't responding: a toast names it; the field keeps the name", async () => {
    api.renameRoom.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await rename('Patio', 'Garden')
    expect(toast()).toBe("Patio isn't responding")
    expect(field().value).toBe('Garden')
    expect(document.activeElement).toBe(field())
    expect(button('Save').getAttribute('aria-disabled')).toBe('false')
  })

  test('after Rename anyway fails, focus is back on the field', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await rename('Patio', 'Den')
    click(button('Rename anyway'))
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Den')
    expect(document.activeElement).toBe(field())
  })

  test('a name the hub refuses (422) is flagged on the field', async () => {
    api.renameRoom.mockRejectedValue(
      new ApiError(422, 'http_error', null, [{ type: 'value_error', loc: ['body', 'name'] }]),
    )
    render()
    await rename('Patio', 'Gar\tden')
    expect(field().getAttribute('aria-invalid')).toBe('true')
    expect(target.textContent).toContain('Enter a name of 1 to 30 characters')
    expect(document.activeElement).toBe(field())
    expect(toast()).toBe('')
  })

  test('a control character the hub refuses (422) has its own reason', async () => {
    api.renameRoom.mockRejectedValue(
      new ApiError(422, 'http_error', null, [
        { type: 'control_characters', loc: ['body', 'name'], msg: 'x' },
      ]),
    )
    render()
    await rename('Patio', 'Gar\tden')
    const problem = target.querySelector(`#${field().getAttribute('aria-describedby')}`)
    expect(problem.textContent).toBe("Names can't contain tabs or other control characters")
    type('Garden')
    expect(target.textContent).not.toContain("Names can't contain")
  })

  test('a room left partly renamed (502): a toast says so, naming it', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(502, 'partly_renamed', 'Kitchen'))
    render()
    await rename('Kitchen', 'Cafe')
    expect(toast()).toBe('Kitchen is only partly renamed: check it in the Sonos app')
  })

  test('a name the speaker refuses (409): a toast says so', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(409, 'not_supported'))
    render()
    await rename('Patio', 'Garden')
    expect(toast()).toBe("Patio didn't accept that name")
  })

  test('a rename that ends after the page is gone: toasted, nothing focused', async () => {
    const reply = deferred()
    api.renameRoom.mockReturnValue(reply.promise)
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    click(button('Save'))
    unmount(component)
    component = null
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    reply.reject(new ApiError(503, 'unreachable', 'Patio'))
    await settle()
    expect(toast()).toBe("Patio isn't responding")
    expect(focus).not.toHaveBeenCalled()
  })

  test('a rename that ends after Cancel: still toasted, the field stays closed', async () => {
    const reply = deferred()
    api.renameRoom.mockReturnValue(reply.promise)
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    click(button('Save'))
    click(button('Cancel'))
    reply.resolve(null)
    await settle()
    expect(toast()).toBe('Renamed Patio to Garden')
    expect(field()).toBeNull()
  })
})

describe('room settings', () => {
  test("Settings… opens the room's sheet; closed, focus is back on its button", async () => {
    render()
    const open = labelled('Settings for Patio')
    expect(open.textContent.trim()).toBe('Settings…')
    open.focus()
    click(open)
    await settle()
    const dialog = target.querySelector('dialog')
    expect(dialog.open).toBe(true)
    expect(dialog.querySelector('h2').textContent).toBe('Patio settings')
    expect(api.getRoomSettings).toHaveBeenCalledWith('PAT')
    dialog.querySelector('button.done').focus()
    click([...dialog.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Done'))
    await settle()
    expect(dialog.open).toBe(false)
    expect(document.activeElement).toBe(labelled('Settings for Patio'))
  })

  test('the sheet names the room as the live state has it', async () => {
    render()
    click(labelled('Settings for Patio'))
    await settle()
    live.set(home({ rooms: { PAT: { name: 'Garden' } } }))
    flushSync()
    expect(target.querySelector('dialog h2').textContent).toBe('Garden settings')
  })
})
