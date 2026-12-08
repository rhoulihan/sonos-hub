import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { deferred } from '../../test/home.js'
import { reactive } from '../../test/reactive.svelte.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { focus } from '../lib/focus.svelte.js'
import { toast } from '../lib/toast.svelte.js'
import GroupSheet from './GroupSheet.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  join: vi.fn(),
  unjoin: vi.fn(),
  setRoomVolume: vi.fn(),
  setMute: vi.fn(),
}))

const room = (uuid, name, online = true) => ({ uuid, name, online, volume: 20, muted: false })
const ROOMS = [
  room('DEN', 'Den'),
  room('KIT', 'Kitchen'),
  room('LR', 'Living Room'),
  room('PAT', 'Patio'),
]

let target
let component
let props
let requests // one per join/unjoin call, settled by the test

function render(members, coord = 'LR') {
  props = reactive({ coord, name: 'Living Room', members, rooms: ROOMS })
  component = mount(GroupSheet, { target, props })
  flushSync()
}

/** A room's join/leave key: its legend is the room's name; pressed while it is in the group. */
const key = (name) =>
  [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === name)
const inGroup = (name) => key(name).getAttribute('aria-pressed') === 'true'
const labelled = (label) => target.querySelector(`[aria-label="${label}"]`)
const alert = () => target.querySelector('[role=alert]').textContent

async function tick(name) {
  key(name).click() // a tap
  flushSync()
  await Promise.resolve() // the sheet's queue starts the request on the next microtask
  flushSync()
}

async function settle(index, error) {
  if (error) requests[index].reject(error)
  else requests[index].resolve(null)
  await vi.waitFor(() => {}) // let the sheet's chain run
  await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

function open() {
  component.open()
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  requests = []
  const pending = () => {
    const request = deferred()
    requests.push(request)
    return request.promise
  }
  api.join.mockReset().mockImplementation(pending)
  api.unjoin.mockReset().mockImplementation(pending)
  api.setRoomVolume.mockReset().mockResolvedValue(null)
  api.setMute.mockReset().mockResolvedValue(null)
  focus.reset()
  toast.clear()
  // jsdom has no showModal(): open and close as a browser does, with its close event.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    if (!this.open) return
    this.open = false
    this.dispatchEvent(new Event('close'))
  }
})

afterEach(() => {
  unmount(component)
  target.remove()
  focus.reset()
  toast.clear()
  delete HTMLDialogElement.prototype.showModal
  delete HTMLDialogElement.prototype.close
})

test('a key per room, pressed and lit when the room is in the group', () => {
  render(['LR', 'DEN'])
  expect(ROOMS.map((r) => inGroup(r.name))).toEqual([true, false, true, false])
  const led = key('Den').querySelector('.led')
  expect(led.classList.contains('green')).toBe(true)
  expect(led.classList.contains('on')).toBe(true)
  expect(key('Kitchen').querySelector('.led').classList.contains('on')).toBe(false)
})

test('opening it puts its group on the display: the group is the one last controlled', () => {
  render(['LR', 'DEN'])
  open()
  expect(target.querySelector('dialog').open).toBe(true)
  expect(focus.touched.coord).toBe('LR')
})

test('pressing a room joins it to the coordinator', async () => {
  render(['LR', 'DEN'])
  await tick('Kitchen')
  expect(api.join).toHaveBeenCalledWith('KIT', 'LR')
})

test('releasing a room unjoins it', async () => {
  render(['LR', 'DEN'])
  await tick('Den')
  expect(api.unjoin).toHaveBeenCalledWith('DEN')
})

test('a row is disabled while its request is pending', async () => {
  render(['LR', 'DEN'])
  await tick('Kitchen')
  expect(key('Kitchen').disabled).toBe(true)
  expect(inGroup('Kitchen')).toBe(true) // what the user asked for, meanwhile
  props.members = ['LR', 'DEN', 'KIT']
  await settle(0)
  expect(key('Kitchen').disabled).toBe(false)
  expect(inGroup('Kitchen')).toBe(true)
})

test('requests go one at a time, in the order they were made', async () => {
  render(['LR'])
  await tick('Kitchen')
  await tick('Den')
  expect(api.join).toHaveBeenCalledTimes(1)
  expect(api.join).toHaveBeenLastCalledWith('KIT', 'LR')
  await settle(0)
  expect(api.join).toHaveBeenCalledTimes(2)
  expect(api.join).toHaveBeenLastCalledWith('DEN', 'LR')
})

test('a failed request is undone and says why', async () => {
  render(['LR'])
  await tick('Kitchen')
  await settle(0, new ApiError(503, 'unreachable', 'Kitchen'))
  expect(inGroup('Kitchen')).toBe(false)
  expect(alert()).toBe("Kitchen isn't responding")
})

test('a failed request does not stop the next one', async () => {
  render(['LR'])
  await tick('Kitchen')
  await tick('Den')
  await settle(0, new ApiError(503, 'unreachable', 'Kitchen'))
  expect(api.join).toHaveBeenLastCalledWith('DEN', 'LR')
})

test('releasing the coordinator: it leads a group of its own, so its key shows pressed again', async () => {
  render(['LR', 'DEN', 'KIT'])
  await tick('Living Room')
  expect(api.unjoin).toHaveBeenCalledWith('LR')
  props.members = ['LR'] // the state arrives first: the coordinator alone, still in "this group"
  flushSync()
  await settle(0)
  expect(inGroup('Living Room')).toBe(true)
  expect(key('Living Room').disabled).toBe(true)
  expect(inGroup('Den')).toBe(false)
})

test('a request that succeeds but changes no state: the key follows the state', async () => {
  render(['LR'])
  await tick('Kitchen')
  await settle(0) // no new state came (e.g. the socket is down)
  expect(inGroup('Kitchen')).toBe(false)
  props.members = ['LR', 'KIT'] // it arrives later
  flushSync()
  expect(inGroup('Kitchen')).toBe(true)
})

test('offline rooms, and a coordinator alone, cannot be changed', () => {
  render(['LR'])
  expect(key('Living Room').disabled).toBe(true)
  props.rooms = ROOMS.map((r) => (r.uuid === 'PAT' ? { ...r, online: false } : r))
  flushSync()
  expect(key('Patio').disabled).toBe(true)
  expect(key('Den').disabled).toBe(false)
})

test("a mini fader and MUTE for each room in the group; a room that joins gets them", () => {
  render(['LR', 'DEN'])
  expect(labelled('Den volume').value).toBe('20')
  expect(labelled('Mute Den').getAttribute('aria-pressed')).toBe('false')
  expect(labelled('Kitchen volume')).toBeNull()
  expect(labelled('Mute Kitchen')).toBeNull()
  props.members = ['LR', 'DEN', 'KIT']
  flushSync()
  expect(labelled('Kitchen volume')).not.toBeNull()
})

test('a fader sets its room, and MUTE mutes it', () => {
  render(['LR', 'DEN'])
  const fader = labelled('Den volume')
  fader.value = '45'
  fader.dispatchEvent(new Event('input', { bubbles: true }))
  flushSync()
  expect(api.setRoomVolume).toHaveBeenCalledWith('DEN', 45)
  labelled('Mute Den').click()
  flushSync()
  expect(api.setMute).toHaveBeenCalledWith('DEN', true)
  expect(labelled('Mute Den').getAttribute('aria-pressed')).toBe('true') // at once
})

test('a fader that fails says why in the sheet, not on the display under it', async () => {
  api.setRoomVolume.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Den'))
  render(['LR', 'DEN'])
  open()
  const fader = labelled('Den volume')
  fader.value = '45'
  fader.dispatchEvent(new Event('input', { bubbles: true }))
  await vi.waitFor(() => expect(alert()).toBe("Den isn't responding"))
  expect(toast.text).toBe('')
})

test("a fader's error stays for the rest of its drag; the next drag clears it", async () => {
  api.setRoomVolume.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Den'))
  render(['LR', 'DEN'])
  open()
  const fader = labelled('Den volume')
  const move = (value) => {
    fader.value = String(value)
    fader.dispatchEvent(new Event('input', { bubbles: true }))
    flushSync()
  }
  move(45)
  await vi.waitFor(() => expect(alert()).toBe("Den isn't responding"))
  move(50) // the same drag: sent once the throttle's 150 ms are up
  await vi.waitFor(() => expect(api.setRoomVolume).toHaveBeenCalledTimes(2))
  await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
  expect(api.setRoomVolume).toHaveBeenLastCalledWith('DEN', 50)
  expect(alert()).toBe("Den isn't responding")
  fader.dispatchEvent(new Event('change', { bubbles: true })) // let go
  move(55) // a new drag
  flushSync()
  expect(alert()).toBe('')
  await vi.waitFor(() => expect(api.setRoomVolume).toHaveBeenLastCalledWith('DEN', 55))
})

test('an error the app reports while the sheet is open shows in the sheet too', () => {
  toast.report(new ApiError(503, 'unreachable', 'Kitchen')) // before it opened: not the sheet's
  render(['LR'])
  open()
  expect(alert()).toBe('')
  toast.dismiss()
  toast.report(new ApiError(503, 'unreachable', 'Patio')) // e.g. a play sent before it opened
  flushSync()
  expect(alert()).toBe("Patio isn't responding")
  target.querySelector('dialog').close()
  open() // opened again: a clean slate, though the display still holds that error
  expect(alert()).toBe('')
})

test('closed, it says nothing of the app errors', () => {
  render(['LR'])
  toast.report(new ApiError(503, 'unreachable', 'Patio'))
  flushSync()
  expect(alert()).toBe('')
})
