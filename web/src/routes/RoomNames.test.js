import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { mountDisplay } from '../../test/display.js'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, group, home } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { display } from '../lib/display.svelte.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import RoomNames from './RoomNames.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  renameRoom: vi.fn(),
  getRoomSettings: vi.fn(),
  updateRoomSettings: vi.fn(),
  createPair: vi.fn(),
  separatePair: vi.fn(),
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
let screen // the display, where a rename's form opens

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
/** The rename's field: the display's form. */
const field = () => screen.entry()
const text = (element) => element.textContent.replace(/\s+/g, ' ').trim()
const toast = () => appToast.text

function click(element) {
  element.click()
  flushSync()
}

function type(value) {
  screen.type(value)
}

function key(element, name) {
  element.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }))
  flushSync()
}

/** Open Rename on `name`'s row, type `value` in the display and SAVE. */
async function rename(name, value) {
  click(labelled(`Rename ${name}`))
  await settle()
  type(value)
  click(screen.key('Save'))
  await settle()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  display.reset()
  screen = mountDisplay()
  api.renameRoom.mockReset().mockResolvedValue(null)
  api.createPair.mockReset().mockResolvedValue(null)
  api.separatePair.mockReset().mockResolvedValue({ room: 'DEN', name: 'Den', same_name: false })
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
  screen.destroy()
  display.reset()
  delete HTMLDialogElement.prototype.showModal
  delete HTMLDialogElement.prototype.close
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('the list', () => {
  test('every room by name, on tape, with its model and whether it is online', () => {
    render(home({ rooms: { PAT: { model: 'Connect:Amp' }, DEN: { online: false } } }))
    expect(rows().map((li) => text(li.querySelector('.room-name .tape')))).toEqual([
      'Den',
      'Kitchen',
      'Living Room',
      'Patio',
    ])
    expect(rows().map((li) => text(li.querySelector('.room-text')))).toEqual([
      'Den Play:3 · Offline Change it once it is back online',
      'Kitchen Play:3 · Online',
      'Living Room Play:3 · Online',
      'Patio Connect:Amp · Online',
    ])
  })

  test('an offline room cannot be renamed, set up or paired, and says why', () => {
    render(home({ rooms: { DEN: { online: false } } }))
    for (const name of ['Rename Den', 'Settings for Den', 'Pair Den']) {
      const button = labelled(name)
      expect(button.disabled).toBe(true)
      const reason = target.querySelector(`#${button.getAttribute('aria-describedby')}`)
      expect(reason.textContent).toBe('Change it once it is back online')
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

describe('renaming, in the display', () => {
  test('Rename opens RENAME <ROOM> in the display, the name selected; Save trims it', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    expect(display.form).toMatchObject({ title: 'RENAME PATIO', value: 'Patio', maxLength: 30 })
    const input = field()
    expect(input.value).toBe('Patio')
    expect(document.activeElement).toBe(input)
    expect([input.selectionStart, input.selectionEnd]).toEqual([0, 5])
    expect(input.getAttribute('aria-label')).toBe('RENAME PATIO')
    expect(input.maxLength).toBe(30)

    type('  Garden ')
    click(screen.key('Save'))
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Garden')
    expect(toast()).toBe('Renamed Patio to Garden')
    expect(field()).toBeNull()
    expect(document.activeElement).toBe(labelled('Rename Patio')) // the name comes with the state
  })

  test('Enter in the field saves too', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    screen.enter()
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Garden')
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

  test('busy until answered: SAVE off, the title "…"; another SAVE sends nothing', async () => {
    const reply = deferred()
    api.renameRoom.mockReturnValue(reply.promise)
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    expect(screen.key('Save').getAttribute('aria-disabled')).toBe('false')
    click(screen.key('Save'))
    expect(display.busy).toBe(true)
    expect(screen.key('Save').getAttribute('aria-disabled')).toBe('true')
    expect(document.querySelector('.display .mirror').textContent).toBe('RENAME PATIO…')
    click(screen.key('Save'))
    screen.enter()
    expect(api.renameRoom).toHaveBeenCalledOnce()
    reply.resolve(null)
    await settle()
    expect(field()).toBeNull()
    expect(display.busy).toBe(false)
  })

  test('Cancel or Escape closes the form, sends nothing and puts focus back', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    click(screen.key('Cancel'))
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

  test('an empty name: says what it wants in the title line, sends nothing', async () => {
    render()
    await rename('Patio', '   ')
    expect(api.renameRoom).not.toHaveBeenCalled()
    expect(display.form).not.toBeNull()
    expect(toast()).toBe('Enter a name of 1 to 30 characters')
    expect(field().getAttribute('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(field())
    type('Garden')
    expect(field().getAttribute('aria-invalid')).toBe(null) // typing clears it
    expect(toast()).toBe('')
  })

  test('only one room at a time: Rename on another moves the form there', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    click(labelled('Rename Den'))
    await settle()
    expect(display.form.title).toBe('RENAME DEN')
    expect(field().value).toBe('Den')
    type('Study')
    click(screen.key('Save'))
    await settle()
    expect(api.renameRoom.mock.calls).toEqual([['DEN', 'Study']])
  })

  test('another form in its place (a Spotify paste): the rename stops', async () => {
    render()
    await rename('Patio', 'Kitchen') // asks about the name
    expect(target.querySelector('[role="group"]')).not.toBeNull()
    display.openForm({ title: 'PASTE ADDRESS', onSave() {} })
    flushSync()
    expect(target.querySelector('[role="group"]')).toBeNull()
    display.saveForm('Garden')
    await settle()
    expect(api.renameRoom).not.toHaveBeenCalled()
  })

  test('the page gone: its form closes', async () => {
    render()
    click(labelled('Rename Patio'))
    await settle()
    unmount(component)
    component = null
    flushSync()
    expect(display.form).toBe(null)
  })
})

describe('a name another room has', () => {
  test('asks first, in the page; Cancel goes back to the form, Rename anyway sends', async () => {
    render()
    await rename('Patio', 'Kitchen')
    expect(api.renameRoom).not.toHaveBeenCalled()
    const ask = target.querySelector('[role="group"]')
    expect(ask.getAttribute('aria-label')).toBe('Kitchen already exists — rename anyway?')
    expect(ask.textContent).toContain('Kitchen already exists — rename anyway?')
    expect(row('Patio').contains(ask)).toBe(true)
    expect(document.activeElement).toBe(button('Cancel'))
    expect(field().value).toBe('Kitchen') // the form stays open meanwhile

    click(button('Cancel'))
    await settle()
    expect(target.querySelector('[role="group"]')).toBeNull()
    expect(document.activeElement).toBe(field())
    expect(field().value).toBe('Kitchen')

    click(screen.key('Save'))
    await settle()
    click(button('Rename anyway'))
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Kitchen')
    expect(toast()).toBe('Renamed Patio to Kitchen')
    expect(field()).toBeNull()
  })

  test('SAVE again on the same name: focus goes back to the question', async () => {
    render()
    await rename('Patio', 'Kitchen')
    expect(document.activeElement).toBe(button('Cancel'))
    screen.key('Save').focus()
    click(screen.key('Save'))
    await settle()
    expect(target.querySelectorAll('[role="group"]')).toHaveLength(1)
    expect(document.activeElement).toBe(button('Cancel'))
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
    click(screen.key('Save'))
    await settle()
    type('Garden')
    expect(target.querySelector('[role="group"]')).toBeNull()
    click(screen.key('Save'))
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

describe('when the hub says no, the form stays and says why', () => {
  test("a room that isn't responding: its message, and the field keeps the name", async () => {
    api.renameRoom.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await rename('Patio', 'Garden')
    expect(toast()).toBe("Patio isn't responding")
    expect(display.form).not.toBeNull()
    expect(field().value).toBe('Garden')
    expect(field().getAttribute('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(field())
    expect(display.busy).toBe(false) // settled: SAVE again
    expect(screen.key('Save').getAttribute('aria-disabled')).toBe('false')
  })

  test('its message dismissed by a tap: the same words later are not its to dismiss', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await rename('Patio', 'Garden')
    document.querySelector('.display .screen').click() // a tap on the dots
    flushSync()
    expect(toast()).toBe('')
    appToast.report(new ApiError(503, 'unreachable', 'Patio')) // e.g. a volume change elsewhere
    flushSync()
    click(screen.key('Cancel'))
    await settle()
    expect(toast()).toBe("Patio isn't responding")
  })

  test('a room gone offline, its form open (Review Focus 5): it stays; Save says why', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    live.set(home({ rooms: { PAT: { online: false } } }))
    await settle()
    expect(labelled('Rename Patio').disabled).toBe(true)
    expect(display.form.title).toBe('RENAME PATIO') // still open
    click(screen.key('Save'))
    await settle()
    expect(api.renameRoom).toHaveBeenCalledWith('PAT', 'Garden')
    expect(toast()).toBe("Patio isn't responding")
    expect(field().value).toBe('Garden')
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
    expect(toast()).toBe('Enter a name of 1 to 30 characters')
    expect(document.activeElement).toBe(field())
  })

  test('a control character the hub refuses (422) has its own reason', async () => {
    api.renameRoom.mockRejectedValue(
      new ApiError(422, 'http_error', null, [
        { type: 'control_characters', loc: ['body', 'name'], msg: 'x' },
      ]),
    )
    render()
    await rename('Patio', 'Gar\tden')
    expect(toast()).toBe("Names can't contain tabs or other control characters")
    type('Garden')
    expect(toast()).toBe('')
  })

  test('a room left partly renamed (502): it says so, naming it', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(502, 'partly_renamed', 'Kitchen'))
    render()
    await rename('Kitchen', 'Cafe')
    expect(toast()).toBe('Kitchen is only partly renamed: check it in the Sonos app')
  })

  test('a name the speaker refuses (409): it says so', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(409, 'not_supported'))
    render()
    await rename('Patio', 'Garden')
    expect(toast()).toBe("Patio didn't accept that name")
    expect(field().getAttribute('aria-invalid')).toBe('true')
  })

  test('Cancel then: the form goes, and so does its message', async () => {
    api.renameRoom.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    render()
    await rename('Patio', 'Garden')
    click(screen.key('Cancel'))
    await settle()
    expect(field()).toBeNull()
    expect(toast()).toBe('')
  })

  test('a rename that ends after the page is gone: said, nothing focused', async () => {
    const reply = deferred()
    api.renameRoom.mockReturnValue(reply.promise)
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    click(screen.key('Save'))
    unmount(component)
    component = null
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    reply.reject(new ApiError(503, 'unreachable', 'Patio'))
    await settle()
    expect(toast()).toBe("Patio isn't responding")
    expect(focus).not.toHaveBeenCalled()
  })

  test('a rename that ends after Cancel: still said, the form stays closed', async () => {
    const reply = deferred()
    api.renameRoom.mockReturnValue(reply.promise)
    render()
    click(labelled('Rename Patio'))
    await settle()
    type('Garden')
    click(screen.key('Save'))
    click(screen.key('Cancel'))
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
    const done = [...dialog.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Done')
    done.focus()
    click(done)
    await settle()
    expect(dialog.open).toBe(false)
    expect(document.activeElement).toBe(labelled('Settings for Patio'))
  })

  test("the sheet's tape has the room's channel: its group's strip on Rooms", async () => {
    render()
    click(labelled('Settings for Patio'))
    await settle()
    expect(text(target.querySelector('dialog .tape'))).toBe('CH 2 · Patio')
    click([...target.querySelectorAll('dialog button')].find((b) => text(b) === 'Done'))
    click(labelled('Settings for Den'))
    await settle()
    expect(text(target.querySelector('dialog .tape'))).toBe('CH 1 · Den') // Living Room's group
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

describe('stereo pairs', () => {
  // Every room on its own: Living Room and Den (Play:3s) can pair; Kitchen is a Play:5.
  const apart = (rooms = {}) => {
    const models = { KIT: { model: 'Play:5' }, PAT: { model: 'Connect:Amp' } }
    const state = home({ rooms: { ...models, ...rooms } })
    state.groups = Object.keys(state.rooms).map((uuid) => group(uuid, [uuid]))
    return state
  }
  const paired = () => {
    const state = apart({ LR: { member_uuids: ['LR', 'DEN'], stereo_pair: true } })
    delete state.rooms.DEN
    state.groups = state.groups.filter((g) => g.coordinator_uuid !== 'DEN')
    return state
  }
  const panel = () => target.querySelector('.pairing')
  const radio = (legend, name) => {
    const set = [...panel().querySelectorAll('fieldset')].find(
      (f) => f.querySelector('legend').textContent === legend,
    )
    return [...set.querySelectorAll('label')].find((l) => text(l) === name)?.querySelector('input')
  }
  const choices = (legend) => {
    const set = [...panel().querySelectorAll('fieldset')].find(
      (f) => f.querySelector('legend').textContent === legend,
    )
    return set ? [...set.querySelectorAll('label')].map(text) : []
  }
  const confirmPair = () => [...panel().querySelectorAll('button')].find((b) => text(b) === 'Pair')

  function choose(input) {
    input.click()
    flushSync()
  }

  test('Pair… on a room of one speaker with another of its model; Separate on a pair', () => {
    render(apart())
    expect(labelled('Pair Living Room').textContent.trim()).toBe('Pair…')
    expect(labelled('Pair Den')).not.toBeNull()
    expect(labelled('Pair Kitchen')).toBeNull() // no other Play:5
    expect(labelled('Pair Patio')).toBeNull()
    live.set(paired())
    flushSync()
    expect(labelled('Pair Living Room')).toBeNull()
    expect(labelled('Separate Living Room').textContent.trim()).toBe('Separate')
    expect(text(row('Living Room').querySelector('.meta'))).toBe('Play:3 · Stereo pair · Online')
  })

  test('a room of several speakers but no stereo pair is neither paired nor separated', () => {
    render(apart({ LR: { member_uuids: ['LR', 'SAT'] } })) // a home theatre's satellite
    expect(labelled('Pair Living Room')).toBeNull()
    expect(labelled('Separate Living Room')).toBeNull()
    expect(labelled('Pair Den')).toBeNull() // Living Room is no partner for it
  })

  test('Pair… offers the online rooms of its model; the only one is chosen already', async () => {
    render(apart({ KIT: { model: 'Play:3', online: false } }))
    click(labelled('Pair Living Room'))
    await settle()
    expect(panel().getAttribute('aria-label')).toBe('Pair Living Room')
    expect(choices('Pair with')).toEqual(['Den'])
    expect(radio('Pair with', 'Den').checked).toBe(true)
    expect(document.activeElement).toBe(radio('Pair with', 'Den'))
    expect(choices('Left speaker')).toEqual(['Living Room', 'Den'])
    expect(radio('Left speaker', 'Living Room').checked).toBe(true)
    expect(panel().textContent).toContain('The pair will be called Living Room')
    expect(confirmPair().disabled).toBe(false)
  })

  test('the left speaker names the pair; Pair asks first, then pairs', async () => {
    render(apart())
    click(labelled('Pair Living Room'))
    await settle()
    choose(radio('Left speaker', 'Den'))
    expect(panel().textContent).toContain('The pair will be called Den')
    click(confirmPair())
    const question = panel().querySelector('[role="group"].ask')
    expect(question.getAttribute('aria-label')).toBe(
      'The two speakers will become one room, named after the left speaker',
    )
    expect(api.createPair).not.toHaveBeenCalled()
    click([...question.querySelectorAll('button')].find((b) => text(b) === 'Pair'))
    await settle()
    expect(api.createPair).toHaveBeenCalledWith('DEN', 'LR')
    expect(toast()).toBe('Paired Den and Living Room')
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(labelled('Rename Den'))
  })

  test('of several, none is chosen first; another choice puts its room on the left', async () => {
    render(apart({ KIT: { model: 'Play:3' } }))
    click(labelled('Pair Living Room'))
    await settle()
    expect(choices('Pair with')).toEqual(['Den', 'Kitchen'])
    expect(radio('Pair with', 'Den').checked || radio('Pair with', 'Kitchen').checked).toBe(false)
    expect(choices('Left speaker')).toEqual([])
    expect(confirmPair().disabled).toBe(true)
    choose(radio('Pair with', 'Den'))
    choose(radio('Left speaker', 'Den'))
    choose(radio('Pair with', 'Kitchen'))
    expect(choices('Left speaker')).toEqual(['Living Room', 'Kitchen'])
    expect(radio('Left speaker', 'Living Room').checked).toBe(true)
  })

  test('grouped rooms: it says which must be ungrouped first, and Pair is off', async () => {
    render() // Living Room, Den and Kitchen (all Play:3s here) grouped
    click(labelled('Pair Living Room'))
    await settle()
    const problem = () => text(panel().querySelector('.problem'))
    expect(problem()).toBe('Living Room is grouped with other rooms: ungroup it first')
    choose(radio('Pair with', 'Den'))
    expect(problem()).toBe('Living Room and Den are grouped with other rooms: ungroup them first')
    expect(confirmPair().disabled).toBe(true)
    expect(radio('Pair with', 'Den').getAttribute('aria-describedby')).toBe(
      panel().querySelector('.problem').id,
    )
  })

  test('none of its model online and on its own: it says so', async () => {
    render(apart({ DEN: { online: false } }))
    click(labelled('Pair Living Room'))
    await settle()
    expect(text(panel())).toContain('No other Play:3 is online to pair with')
    expect(panel().querySelector('fieldset')).toBeNull()
    expect(document.activeElement).toBe(button('Close'))
  })

  test('Close or Escape closes it, sends nothing and puts focus back on Pair…', async () => {
    render(apart())
    click(labelled('Pair Living Room'))
    await settle()
    click(button('Close'))
    await settle()
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(labelled('Pair Living Room'))
    click(labelled('Pair Living Room'))
    await settle()
    key(radio('Left speaker', 'Den'), 'Escape')
    await settle()
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(labelled('Pair Living Room'))
    expect(api.createPair).not.toHaveBeenCalled()
  })

  test('one room at a time: Rename elsewhere closes it, Pair… closes a rename', async () => {
    render(apart())
    click(labelled('Pair Living Room'))
    await settle()
    click(labelled('Rename Den'))
    await settle()
    expect(panel()).toBeNull()
    expect(field()).not.toBeNull()
    click(labelled('Pair Living Room'))
    await settle()
    expect(field()).toBeNull()
    expect(panel()).not.toBeNull()
  })

  test('a pairing the hub refuses: its reason in a toast, the choice kept', async () => {
    const reason = 'Den is grouped with other rooms: ungroup it first'
    api.createPair.mockRejectedValue(new ApiError(409, 'cannot_pair', null, null, reason))
    render(apart())
    click(labelled('Pair Living Room'))
    await settle()
    click(confirmPair())
    click([...panel().querySelectorAll('.ask button')].find((b) => text(b) === 'Pair'))
    await settle()
    expect(toast()).toBe(reason)
    expect(panel()).not.toBeNull()
    expect(document.activeElement).toBe(radio('Pair with', 'Den'))
  })

  test('busy until the hub answers: Pair is off meanwhile', async () => {
    const reply = deferred()
    api.createPair.mockReturnValue(reply.promise)
    render(apart())
    click(labelled('Pair Living Room'))
    await settle()
    click(confirmPair())
    click([...panel().querySelectorAll('.ask button')].find((b) => text(b) === 'Pair'))
    expect(confirmPair().disabled).toBe(true)
    reply.resolve(null)
    await settle()
    expect(api.createPair).toHaveBeenCalledTimes(1)
  })

  test('a pairing that ends after the page is gone is only toasted', async () => {
    const reply = deferred()
    api.createPair.mockReturnValue(reply.promise)
    render(apart())
    click(labelled('Pair Living Room'))
    await settle()
    click(confirmPair())
    click([...panel().querySelectorAll('.ask button')].find((b) => text(b) === 'Pair'))
    unmount(component)
    component = null
    reply.resolve(null)
    await settle()
    expect(toast()).toBe('Paired Living Room and Den')
  })

  test('Separate asks first, then separates; focus is back on Rename', async () => {
    render(paired())
    click(labelled('Separate Living Room'))
    expect(text(row('Living Room'))).toContain('Separate Living Room into two rooms?')
    expect(api.separatePair).not.toHaveBeenCalled()
    click(button('Separate'))
    await settle()
    expect(api.separatePair).toHaveBeenCalledWith('LR')
    expect(toast()).toBe('Living Room is two rooms again')
    expect(document.activeElement).toBe(labelled('Rename Living Room'))
  })

  test('a separation the hub refuses: a toast says why; focus is back on Separate', async () => {
    api.separatePair.mockRejectedValue(new ApiError(503, 'unreachable', 'Living Room'))
    render(paired())
    click(labelled('Separate Living Room'))
    click(button('Separate'))
    await settle()
    expect(toast()).toBe("Living Room isn't responding")
    expect(document.activeElement).toBe(labelled('Separate Living Room'))
  })

  test('both rooms left with one name: a toast says so; Rename opens on the right', async () => {
    const reply = { room: 'DEN', name: 'Living Room', same_name: true }
    api.separatePair.mockResolvedValue(reply)
    render(paired())
    click(labelled('Separate Living Room'))
    click(button('Separate'))
    await settle()
    expect(toast()).toBe('Both speakers are called Living Room — rename one')
    expect(field()).toBeNull() // the state has no room DEN yet
    live.set(apart({ DEN: { name: 'Living Room' } }))
    await settle()
    expect(display.form.title).toBe('RENAME LIVING ROOM')
    expect(document.activeElement).toBe(field())
    expect(field().value).toBe('Living Room')
    click(screen.key('Cancel'))
    await settle()
    const right = rows()[2] // DEN, after Living Room's own row
    expect(document.activeElement).toBe(right.querySelector('button'))
    expect(text(right.querySelector('button'))).toBe('Rename')
  })

  /** Separate Living Room, the speakers leaving both rooms one name: Rename is to open on Den. */
  async function separateWithOneName() {
    api.separatePair.mockResolvedValue({ room: 'DEN', name: 'Living Room', same_name: true })
    render(paired())
    click(labelled('Separate Living Room'))
    click(button('Separate'))
    await settle()
  }

  test('Rename on the right room waits until it is online', async () => {
    await separateWithOneName()
    live.set(apart({ DEN: { name: 'Living Room', online: false } }))
    await settle()
    expect(field()).toBeNull()
    live.set(apart({ DEN: { name: 'Living Room' } }))
    await settle()
    expect(field()).not.toBeNull()
    expect(document.activeElement).toBe(field())
  })

  test("Rename does not open once a room's settings have been opened meanwhile", async () => {
    await separateWithOneName()
    click(labelled('Settings for Patio'))
    await settle()
    live.set(apart({ DEN: { name: 'Living Room' } }))
    await settle()
    expect(field()).toBeNull()
    expect(target.querySelector('dialog').open).toBe(true)
  })

  test('Rename does not open once focus has moved on to anything else', async () => {
    const elsewhere = document.createElement('button') // e.g. the alarm form, or a nav link
    document.body.append(elsewhere)
    await separateWithOneName()
    elsewhere.focus()
    live.set(apart({ DEN: { name: 'Living Room' } }))
    await settle()
    expect(field()).toBeNull()
    expect(document.activeElement).toBe(elsewhere)
    elsewhere.remove()
  })

  test('Rename does not open once the user has tapped anything, focus or not', async () => {
    // Safari doesn't focus a tapped button: the tap itself is moving on.
    const elsewhere = document.createElement('button')
    document.body.append(elsewhere)
    await separateWithOneName()
    elsewhere.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    live.set(apart({ DEN: { name: 'Living Room' } }))
    await settle()
    expect(field()).toBeNull()
    elsewhere.remove()
  })

  test('Rename does not open after a tap while the separation was under way', async () => {
    const reply = deferred()
    api.separatePair.mockReturnValue(reply.promise)
    render(paired())
    click(labelled('Separate Living Room'))
    click(button('Separate'))
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    reply.resolve({ room: 'DEN', name: 'Living Room', same_name: true })
    await settle()
    live.set(apart({ DEN: { name: 'Living Room' } }))
    await settle()
    expect(toast()).toBe('Both speakers are called Living Room — rename one')
    expect(field()).toBeNull()
  })

  test('Rename does not open on a page that is gone', async () => {
    const reply = deferred()
    api.separatePair.mockReturnValue(reply.promise)
    render(paired())
    click(labelled('Separate Living Room'))
    click(button('Separate'))
    unmount(component)
    component = null
    reply.resolve({ room: 'DEN', name: 'Living Room', same_name: true })
    await settle()
    expect(toast()).toBe('Both speakers are called Living Room — rename one')
    expect(display.form).toBe(null)
  })

  test('Escape on Pair closes the panel; in its question, the question first', async () => {
    render(apart())
    click(labelled('Pair Living Room'))
    await settle()
    click(confirmPair())
    const question = panel().querySelector('.ask')
    key(question.querySelector('button'), 'Escape')
    await settle()
    expect(panel()).not.toBeNull()
    expect(panel().querySelector('.ask')).toBeNull()
    expect(document.activeElement).toBe(confirmPair())
    key(confirmPair(), 'Escape')
    await settle()
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(labelled('Pair Living Room'))
  })

  test('an offline pair cannot be separated', () => {
    const state = paired()
    state.rooms.LR.online = false
    render(state)
    expect(labelled('Separate Living Room').disabled).toBe(true)
  })
})
