import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { reactive } from '../../test/reactive.svelte.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import GroupSheet from './GroupSheet.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  join: vi.fn(),
  unjoin: vi.fn(),
}))

const room = (uuid, name, online = true) => ({ uuid, name, online })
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

function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function render(members, coord = 'LR') {
  props = reactive({ coord, name: 'Living Room', members, rooms: ROOMS })
  component = mount(GroupSheet, { target, props })
  flushSync()
}

const box = (name) =>
  [...target.querySelectorAll('label')]
    .find((label) => label.textContent.includes(name))
    .querySelector('input')

async function tick(name) {
  box(name).click() // toggles the box and fires change, as a tap does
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
})

afterEach(() => {
  unmount(component)
  target.remove()
})

test('a box shows whether the room is in the group', () => {
  render(['LR', 'DEN'])
  expect(ROOMS.map((r) => box(r.name).checked)).toEqual([true, false, true, false])
})

test('ticking a room joins it to the coordinator', async () => {
  render(['LR', 'DEN'])
  await tick('Kitchen')
  expect(api.join).toHaveBeenCalledWith('KIT', 'LR')
})

test('unticking a room unjoins it', async () => {
  render(['LR', 'DEN'])
  await tick('Den')
  expect(api.unjoin).toHaveBeenCalledWith('DEN')
})

test('a row is disabled while its request is pending', async () => {
  render(['LR', 'DEN'])
  await tick('Kitchen')
  expect(box('Kitchen').disabled).toBe(true)
  expect(box('Kitchen').checked).toBe(true) // what the user asked for, meanwhile
  props.members = ['LR', 'DEN', 'KIT']
  await settle(0)
  expect(box('Kitchen').disabled).toBe(false)
  expect(box('Kitchen').checked).toBe(true)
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
  expect(box('Kitchen').checked).toBe(false)
  expect(target.querySelector('[role=alert]').textContent).toBe("Kitchen isn't responding")
})

test('a failed request does not stop the next one', async () => {
  render(['LR'])
  await tick('Kitchen')
  await tick('Den')
  await settle(0, new ApiError(503, 'unreachable', 'Kitchen'))
  expect(api.join).toHaveBeenLastCalledWith('DEN', 'LR')
})

test('unticking the coordinator: it leads a group of its own, so its box shows ticked again', async () => {
  render(['LR', 'DEN', 'KIT'])
  await tick('Living Room')
  expect(api.unjoin).toHaveBeenCalledWith('LR')
  props.members = ['LR'] // the state arrives first: the coordinator alone, still in "this group"
  flushSync()
  await settle(0)
  expect(box('Living Room').checked).toBe(true)
  expect(box('Living Room').disabled).toBe(true)
  expect(box('Den').checked).toBe(false)
})

test('a request that succeeds but changes no state: the box follows the state', async () => {
  render(['LR'])
  await tick('Kitchen')
  await settle(0) // no new state came (e.g. the socket is down)
  expect(box('Kitchen').checked).toBe(false)
  props.members = ['LR', 'KIT'] // it arrives later
  flushSync()
  expect(box('Kitchen').checked).toBe(true)
})

test('offline rooms, and a coordinator alone, cannot be changed', () => {
  render(['LR'])
  expect(box('Living Room').disabled).toBe(true)
  props.rooms = ROOMS.map((r) => (r.uuid === 'PAT' ? { ...r, online: false } : r))
  flushSync()
  expect(box('Patio').disabled).toBe(true)
  expect(box('Den').disabled).toBe(false)
})
