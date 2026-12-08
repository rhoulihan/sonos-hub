import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import Alarms from './Alarms.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getAlarms: vi.fn(),
  addAlarm: vi.fn(),
  updateAlarm: vi.fn(),
  setAlarmEnabled: vi.fn(),
  deleteAlarm: vi.fn(),
  getFavorites: vi.fn(),
  getStations: vi.fn(),
}))

const WEEKDAYS = ['MO', 'TU', 'WE', 'TH', 'FR']
const MORNING = {
  id: 1,
  room_uuid: 'LR',
  start: '07:00',
  days: WEEKDAYS,
  enabled: true,
  volume: 20,
  include_linked: false,
  source: { kind: 'favorite', id: 'FV:2/1', title: 'Morning Jazz' },
  duration: '01:00',
}
const WEEKEND = {
  id: 2,
  room_uuid: 'PAT',
  start: '08:30',
  days: ['SA', 'SU'],
  enabled: false,
  volume: 15,
  include_linked: false,
  source: { kind: 'chime', id: null, title: null },
  duration: null,
}
const FAVORITES = [
  { id: 'FV:2/1', title: 'Morning Jazz', art_url: null },
  { id: 'FV:2/2', title: 'Example Radio', art_url: null },
]
const STATIONS = [{ id: 3, name: 'Example FM', url: 'http://example.com/s', logo_url: null }]

/** GET /api/alarms' reply: the alarms the hub can read, and how many it can't. */
const listing = (alarms, unreadable = 0) => ({ alarms, unreadable })

let target
let component

async function render(state = home()) {
  component = mount(Alarms, { target, props: { live: fakeLive(state) } })
  await settle()
}

/** Let pending requests resolve and the page redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const text = (element) => element.textContent.replace(/\s+/g, ' ').trim()
const rows = () => [...target.querySelectorAll('.alarms > li')]
const button = (label) =>
  [...target.querySelectorAll('button')].find((b) => text(b) === label)
const labelled = (label) => target.querySelector(`[aria-label="${label}"]`)
/** The control a <label> with this text names, or the one with this aria-label (a fader, a
 * switch). */
const field = (label) => {
  const tag = [...target.querySelectorAll('label')].find((l) => text(l) === label)
  return tag ? target.querySelector(`#${tag.htmlFor}`) : labelled(label)
}
/** Whether a switch is on. */
const checked = (element) => element.getAttribute('aria-checked') === 'true'
const form = () => target.querySelector('form')
const day = (name) => form().querySelector(`[data-day="${name}"]`)
const options = (select) => [...select.options].map((o) => [o.value, text(o)])
const toast = () => appToast.text

function click(element) {
  element.click()
  flushSync()
}

function choose(select, value) {
  select.value = value
  select.dispatchEvent(new Event('change', { bubbles: true }))
  flushSync()
}

function type(input, value) {
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
}

function key(element, name) {
  element.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }))
  flushSync()
}

async function save() {
  click(button(form().querySelector('[type="submit"]').textContent.trim()))
  await settle()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  api.getAlarms.mockReset().mockResolvedValue(listing([MORNING, WEEKEND]))
  api.addAlarm.mockReset().mockResolvedValue({ id: 3 })
  api.updateAlarm.mockReset().mockResolvedValue(null)
  api.setAlarmEnabled.mockReset().mockResolvedValue(null)
  api.deleteAlarm.mockReset().mockResolvedValue(null)
  api.getFavorites.mockReset().mockResolvedValue(FAVORITES)
  api.getStations.mockReset().mockResolvedValue(STATIONS)
})

afterEach(() => {
  if (component) unmount(component)
  component = null
  target.remove()
  vi.restoreAllMocks()
})

describe('the list', () => {
  test('each alarm: its time, room, days, music, volume and how long it plays', async () => {
    await render()
    expect(rows().map(text)).toEqual([
      expect.stringContaining('07:00 Living Room · Weekdays Morning Jazz · Volume 20 · 1 hour'),
      expect.stringContaining('08:30 Patio · Weekends Sonos Chime · Volume 15 · Until stopped'),
    ])
    expect(target.textContent).toContain('they go off even when the hub is off')
  })

  test("alarms the hub can't read: the rest are listed, and a note says how many", async () => {
    api.getAlarms.mockResolvedValue(listing([MORNING], 1))
    await render()
    expect(rows()).toHaveLength(1)
    expect(target.textContent).toContain("1 alarm set in the Sonos app can't be shown here")
    unmount(component)
    api.getAlarms.mockResolvedValue(listing([], 2))
    await render()
    expect(target.textContent).toContain("2 alarms set in the Sonos app can't be shown here")
    expect(target.textContent).not.toContain('No alarms yet')
    unmount(component)
    api.getAlarms.mockResolvedValue(listing([MORNING]))
    await render()
    expect(target.textContent).not.toContain("can't be shown here")
  })

  test('an alarm whose room the hub does not know says so', async () => {
    api.getAlarms.mockResolvedValue(listing([{ ...MORNING, room_uuid: 'GONE' }]))
    await render()
    expect(text(rows()[0])).toContain('A room not found · Weekdays')
  })

  test('none yet: a hint; one the hub cannot read: why, and Try again', async () => {
    api.getAlarms.mockResolvedValue(listing([]))
    await render()
    expect(target.textContent).toContain('No alarms yet')
    unmount(component)
    api.getAlarms.mockRejectedValue(new ApiError(503, 'unreachable', 'Den'))
    await render()
    expect(target.textContent).toContain("Den isn't responding")
    api.getAlarms.mockResolvedValue(listing([MORNING]))
    click(button('Try again'))
    await settle()
    expect(rows()).toHaveLength(1)
  })
})

describe('on and off', () => {
  const on = (time, room) => labelled(`Alarm at ${time} in ${room}`)

  test('the switch turns it off, and changes nothing else; busy until answered', async () => {
    const reply = deferred()
    api.setAlarmEnabled.mockReturnValue(reply.promise)
    await render()
    expect(checked(on('07:00', 'Living Room'))).toBe(true)
    expect(checked(on('08:30', 'Patio'))).toBe(false)
    click(on('07:00', 'Living Room'))
    expect(api.setAlarmEnabled).toHaveBeenCalledWith(1, false)
    expect(api.updateAlarm).not.toHaveBeenCalled()
    expect(on('07:00', 'Living Room').disabled).toBe(true)
    reply.resolve(null)
    await settle()
    expect(on('07:00', 'Living Room').disabled).toBe(false)
    expect(checked(on('07:00', 'Living Room'))).toBe(false)
  })

  test('a change the hub refuses: back as it was, and a toast says why', async () => {
    api.setAlarmEnabled.mockRejectedValue(new ApiError(503, 'unreachable', 'Den'))
    await render()
    click(on('08:30', 'Patio'))
    await settle()
    expect(checked(on('08:30', 'Patio'))).toBe(false)
    expect(toast()).toBe("Den isn't responding")
  })

  test('an alarm deleted elsewhere: a toast says so, and the list is read again', async () => {
    api.setAlarmEnabled.mockRejectedValue(new ApiError(404, 'unknown_item'))
    await render()
    api.getAlarms.mockResolvedValue(listing([WEEKEND]))
    click(on('07:00', 'Living Room'))
    await settle()
    expect(toast()).toBe('That alarm is gone: it was deleted elsewhere')
    expect(rows()).toHaveLength(1)
    expect(document.activeElement).toBe(target.querySelector('#alarms-heading'))
  })
})

describe('adding', () => {
  test('Add alarm opens the form, focused on the time, with 07:00 every day', async () => {
    await render()
    expect(form()).toBeNull()
    click(button('Add alarm'))
    await settle()
    expect(text(form().querySelector('h3'))).toBe('New alarm')
    expect(document.activeElement).toBe(field('Time'))
    expect(field('Time').value).toBe('07:00')
    expect(field('Room').value).toBe('DEN') // the first room by name
    const week = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU']
    expect(week.map((d) => day(d).getAttribute('aria-pressed'))).toEqual(Array(7).fill('true'))
    expect(field('Music').value).toBe('chime')
    expect(field('Volume').value).toBe('20')
    expect(field('Plays for').value).toBe('01:00')
    expect(checked(field('Include grouped rooms'))).toBe(false)
    expect(button('Add alarm')).toBeUndefined() // the form is open
  })

  test('the music is the chime, the queue, a favorite or a station, read as it opens', async () => {
    await render()
    click(button('Add alarm'))
    await settle()
    expect(api.getFavorites).toHaveBeenCalledOnce()
    expect(options(field('Music'))).toEqual([
      ['chime', 'Sonos Chime'],
      ['queue', "The room's queue"],
      ['favorite:FV:2/1', 'Morning Jazz'],
      ['favorite:FV:2/2', 'Example Radio'],
      ['station:3', 'Example FM'],
    ])
    const groups = [...field('Music').querySelectorAll('optgroup')].map((g) => g.label)
    expect(groups).toEqual(['Sonos Favorites', 'Radio stations'])
  })

  test('Save sends it, then closes the form; focus goes to the new alarm', async () => {
    await render()
    click(button('Add alarm'))
    await settle()
    type(field('Time'), '06:15')
    choose(field('Room'), 'PAT')
    click(button('Weekdays'))
    click(day('FR'))
    choose(field('Music'), 'station:3')
    type(field('Volume'), '35')
    choose(field('Plays for'), '')
    click(field('Include grouped rooms'))
    const added = { ...WEEKEND, id: 3, start: '06:15', days: ['MO', 'TU', 'WE', 'TH'] }
    api.getAlarms.mockResolvedValue(listing([added, MORNING, WEEKEND]))
    await save()
    expect(api.addAlarm).toHaveBeenCalledWith({
      room_uuid: 'PAT',
      start: '06:15',
      days: ['MO', 'TU', 'WE', 'TH'],
      enabled: true,
      volume: 35,
      include_linked: true,
      source: { kind: 'station', id: 3 },
      duration: null,
    })
    expect(toast()).toBe('Added an alarm at 06:15')
    expect(form()).toBeNull()
    expect(rows()).toHaveLength(3)
    expect(document.activeElement).toBe(labelled('Edit the alarm at 06:15 in Patio'))
  })

  test('each day a key with an LED, lit and latched down while the alarm goes off on it', async () => {
    await render()
    click(button('Add alarm'))
    await settle()
    click(button('Weekends'))
    const lit = (d) => day(d).querySelector('.led').classList.contains('on')
    expect(day('SA').classList.contains('key')).toBe(true)
    expect([lit('SA'), lit('SU'), lit('MO')]).toEqual([true, true, false])
    expect(day('MO').getAttribute('aria-pressed')).toBe('false')
  })

  test('the day shortcuts, and no day at all: it goes off once', async () => {
    await render()
    click(button('Add alarm'))
    await settle()
    expect(text(form())).toContain('Goes off every day')
    click(button('Weekends'))
    expect(text(form())).toContain('Goes off on weekends')
    expect(day('SA').getAttribute('aria-pressed')).toBe('true')
    expect(day('MO').getAttribute('aria-pressed')).toBe('false')
    click(day('SA'))
    click(day('SU'))
    expect(text(form())).toContain('Goes off once')
    click(day('WE'))
    expect(text(form())).toContain('Goes off on Wed')
    click(button('Every day'))
    expect(text(form())).toContain('Goes off every day')
  })

  test('favorites that cannot be read: why, and Try again; the rest still offered', async () => {
    api.getFavorites.mockRejectedValue(new ApiError(503, 'unreachable', 'Den'))
    await render()
    click(button('Add alarm'))
    await settle()
    expect(form().textContent).toContain("Den isn't responding")
    expect(options(field('Music'))).toEqual([
      ['chime', 'Sonos Chime'],
      ['queue', "The room's queue"],
      ['station:3', 'Example FM'],
    ])
    api.getFavorites.mockResolvedValue(FAVORITES)
    click(button('Try again'))
    await settle()
    expect(options(field('Music'))).toHaveLength(5)
  })

  test('an empty time: it says what it wants, and nothing is sent', async () => {
    await render()
    click(button('Add alarm'))
    await settle()
    type(field('Time'), '')
    await save()
    expect(api.addAlarm).not.toHaveBeenCalled()
    expect(field('Time').getAttribute('aria-invalid')).toBe('true')
    expect(form().textContent).toContain('Enter a time')
    expect(document.activeElement).toBe(field('Time'))
  })

  test.each([
    ['room_uuid', 'Room', 'Choose a room'],
    ['source', 'Music', 'Choose other music: that is no longer there'],
    ['start', 'Time', 'Enter a time from 00:00 to 23:59'],
  ])('a %s the hub refuses (422) is flagged on its field', async (key, label, problem) => {
    api.addAlarm.mockRejectedValue(
      new ApiError(422, 'http_error', null, [{ loc: ['body', key], type: 'x' }]),
    )
    await render()
    click(button('Add alarm'))
    await settle()
    await save()
    expect(field(label).getAttribute('aria-invalid')).toBe('true')
    expect(form().textContent).toContain(problem)
    expect(document.activeElement).toBe(field(label))
    expect(form()).not.toBeNull()
  })

  test('another alarm for that room at that time (409): a toast says so', async () => {
    api.addAlarm.mockRejectedValue(new ApiError(409, 'not_supported'))
    await render()
    click(button('Add alarm'))
    await settle()
    await save()
    expect(toast()).toBe(
      "The speakers didn't take that alarm: is another set for that room at that time?",
    )
    expect(form()).not.toBeNull()
  })

  test('busy until the hub answers: another Save sends nothing more', async () => {
    const reply = deferred()
    api.addAlarm.mockReturnValue(reply.promise)
    await render()
    click(button('Add alarm'))
    await settle()
    await save()
    await save()
    expect(api.addAlarm).toHaveBeenCalledOnce()
    reply.resolve({ id: 3 })
    await settle()
  })
})

describe('editing', () => {
  test('Edit opens the form with the alarm; Save sends the change', async () => {
    await render()
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    expect(text(form().querySelector('h3'))).toBe('Edit the alarm at 07:00')
    expect(field('Time').value).toBe('07:00')
    expect(field('Room').value).toBe('LR')
    expect(field('Music').value).toBe('favorite:FV:2/1')
    expect(field('Plays for').value).toBe('01:00')
    expect(day('SA').getAttribute('aria-pressed')).toBe('false')
    type(field('Volume'), '30')
    await save()
    expect(api.updateAlarm).toHaveBeenCalledWith(1, {
      room_uuid: 'LR',
      start: '07:00',
      days: WEEKDAYS,
      enabled: true,
      volume: 30,
      include_linked: false,
      source: { kind: 'favorite', id: 'FV:2/1' },
      duration: '01:00',
    })
    expect(toast()).toBe('Saved the alarm at 07:00')
    expect(form()).toBeNull()
    expect(document.activeElement).toBe(labelled('Edit the alarm at 07:00 in Living Room'))
  })

  test('Edit reads it again: what the Sonos app changed meanwhile is in the form', async () => {
    await render()
    api.getAlarms.mockResolvedValue(listing([{ ...MORNING, volume: 50, enabled: false }, WEEKEND]))
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    expect(api.getAlarms).toHaveBeenCalledTimes(2)
    expect(field('Volume').value).toBe('50')
    await save()
    expect(api.updateAlarm.mock.calls[0][1]).toMatchObject({ volume: 50, enabled: false })
  })

  test('an alarm deleted in the Sonos app meanwhile: Edit says so, and it is gone', async () => {
    await render()
    api.getAlarms.mockResolvedValue(listing([WEEKEND]))
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    expect(form()).toBeNull()
    expect(toast()).toBe('That alarm is gone: it was deleted elsewhere')
    expect(rows()).toHaveLength(1)
    expect(document.activeElement).toBe(target.querySelector('#alarms-heading'))
  })

  test('the days say when it goes off, as the days fieldset describes it', async () => {
    await render()
    click(button('Add alarm'))
    await settle()
    const days = form().querySelector('fieldset')
    const when = target.querySelector(`#${days.getAttribute('aria-describedby')}`)
    expect(text(when)).toBe('Goes off every day')
    expect(target.querySelector('[aria-live]')).toBeNull() // the toast is the one live region
  })

  test('an alarm that is off stays off', async () => {
    await render()
    click(labelled('Edit the alarm at 08:30 in Patio'))
    await settle()
    await save()
    expect(api.updateAlarm.mock.calls[0][1]).toMatchObject({ enabled: false, duration: null })
  })

  test('music set in the Sonos app is offered as it is, and kept', async () => {
    const podcast = { ...MORNING, source: { kind: 'other', id: null, title: 'A Podcast' } }
    api.getAlarms.mockResolvedValue(listing([podcast]))
    await render()
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    expect(field('Music').value).toBe('other')
    expect(options(field('Music'))[2]).toEqual(['other', 'As set in the Sonos app: A Podcast'])
    await save()
    expect(api.updateAlarm.mock.calls[0][1].source).toEqual({ kind: 'other' })
  })

  test('its own music is offered while the favorites are read, and its own length', async () => {
    const reply = deferred()
    api.getFavorites.mockReturnValue(reply.promise)
    api.getAlarms.mockResolvedValue(listing([{ ...MORNING, duration: '00:20' }]))
    await render()
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    expect(field('Music').value).toBe('favorite:FV:2/1')
    expect(options(field('Plays for'))).toContainEqual(['00:20', '20 min'])
    expect(field('Plays for').value).toBe('00:20')
    reply.resolve(FAVORITES)
    await settle()
    expect(field('Music').value).toBe('favorite:FV:2/1')
    expect(options(field('Music')).filter(([v]) => v === 'favorite:FV:2/1')).toHaveLength(1)
  })

  test('a room the hub does not know is kept as a choice', async () => {
    api.getAlarms.mockResolvedValue(listing([{ ...MORNING, room_uuid: 'GONE' }]))
    await render()
    click(labelled('Edit the alarm at 07:00 in A room not found'))
    await settle()
    expect(field('Room').value).toBe('GONE')
    expect(options(field('Room')).at(-1)).toEqual(['GONE', 'A room not found'])
  })

  test('Cancel or Escape closes it, sends nothing and puts focus back on Edit', async () => {
    await render()
    const edit = labelled('Edit the alarm at 07:00 in Living Room')
    click(edit)
    await settle()
    click(button('Cancel'))
    await settle()
    expect(form()).toBeNull()
    expect(document.activeElement).toBe(edit)
    click(edit)
    await settle()
    key(field('Time'), 'Escape')
    await settle()
    expect(form()).toBeNull()
    expect(document.activeElement).toBe(edit)
    expect(api.updateAlarm).not.toHaveBeenCalled()
  })

  test('an alarm deleted elsewhere: a toast, the form closes, the list is read', async () => {
    api.updateAlarm.mockRejectedValue(new ApiError(404, 'unknown_item'))
    await render()
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    api.getAlarms.mockResolvedValue(listing([WEEKEND]))
    await save()
    expect(toast()).toBe('That alarm is gone: it was deleted elsewhere')
    expect(form()).toBeNull()
    expect(rows()).toHaveLength(1)
    expect(document.activeElement).toBe(target.querySelector('#alarms-heading'))
  })
})

test('a save that ends after the form moved to another alarm leaves that one be', async () => {
  const reply = deferred()
  api.updateAlarm.mockReturnValue(reply.promise)
  await render()
  click(labelled('Edit the alarm at 07:00 in Living Room'))
  await settle()
  await save()
  click(button('Cancel'))
  await settle()
  click(labelled('Edit the alarm at 08:30 in Patio'))
  await settle()
  reply.reject(new ApiError(422, 'http_error', null, [{ loc: ['body', 'start'], type: 'x' }]))
  await settle()
  expect(text(form().querySelector('h3'))).toBe('Edit the alarm at 08:30')
  expect(field('Time').getAttribute('aria-invalid')).toBe('false')
  expect(toast()).toBe('Something went wrong')
})

describe('deleting', () => {
  test('Delete asks first, then deletes; focus goes to the heading', async () => {
    await render()
    click(labelled('Delete the alarm at 07:00 in Living Room'))
    expect(text(rows()[0])).toContain('Delete the alarm at 07:00 in Living Room?')
    expect(api.deleteAlarm).not.toHaveBeenCalled()
    api.getAlarms.mockResolvedValue(listing([WEEKEND]))
    click(button('Delete'))
    await settle()
    expect(api.deleteAlarm).toHaveBeenCalledWith(1)
    expect(toast()).toBe('Deleted the alarm at 07:00')
    expect(rows()).toHaveLength(1)
    expect(document.activeElement).toBe(target.querySelector('#alarms-heading'))
  })

  test('an alarm that was gone already: a toast says so, and the list is read once', async () => {
    api.deleteAlarm.mockRejectedValue(new ApiError(404, 'unknown_item'))
    await render()
    api.getAlarms.mockClear().mockResolvedValue(listing([WEEKEND]))
    click(labelled('Delete the alarm at 07:00 in Living Room'))
    click(button('Delete'))
    await settle()
    expect(toast()).toBe('That alarm is gone: it was deleted elsewhere')
    expect(api.getAlarms).toHaveBeenCalledOnce()
    expect(document.activeElement).toBe(target.querySelector('#alarms-heading'))
  })

  test('a delete that fails leaves the form open, with what was typed', async () => {
    api.deleteAlarm.mockRejectedValue(new ApiError(503, 'unreachable', 'Den'))
    await render()
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    type(field('Volume'), '30')
    click(labelled('Delete the alarm at 07:00 in Living Room'))
    click(button('Delete'))
    await settle()
    expect(toast()).toBe("Den isn't responding")
    expect(form()).not.toBeNull()
    expect(field('Volume').value).toBe('30')
  })

  test('deleting the alarm being edited closes the form', async () => {
    await render()
    click(labelled('Edit the alarm at 07:00 in Living Room'))
    await settle()
    click(labelled('Delete the alarm at 07:00 in Living Room'))
    click(button('Delete'))
    await settle()
    expect(form()).toBeNull()
  })
})

test('a save that ends after the page is gone is only toasted', async () => {
  const reply = deferred()
  api.addAlarm.mockReturnValue(reply.promise)
  await render()
  click(button('Add alarm'))
  await settle()
  await save()
  unmount(component)
  component = null
  api.getAlarms.mockClear()
  reply.resolve({ id: 3 })
  await settle()
  expect(toast()).toBe('Added an alarm at 07:00')
  expect(api.getAlarms).not.toHaveBeenCalled()
})
