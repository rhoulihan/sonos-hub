import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import Toast from '../routes/Toast.svelte'
import { ApiError } from './api.js'
import { toast } from './toast.svelte.js'

let target
let component

beforeEach(() => {
  vi.useFakeTimers()
  toast.clear()
  target = document.createElement('div')
  document.body.append(target)
  component = mount(Toast, { target })
})

afterEach(() => {
  unmount(component)
  target.remove()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const region = () => target.querySelector('[role=status][aria-live=polite]')

test('shows a message in a live region for 4 s', () => {
  toast.show('Added Test FM')
  flushSync()
  expect(region().textContent.trim()).toBe('Added Test FM')
  vi.advanceTimersByTime(3999)
  flushSync()
  expect(toast.text).toBe('Added Test FM')
  vi.advanceTimersByTime(1)
  flushSync()
  expect(region().textContent.trim()).toBe('')
})

test('a newer message replaces the last, with its own 4 s', () => {
  toast.show('one')
  vi.advanceTimersByTime(3000)
  toast.show('two')
  vi.advanceTimersByTime(3000)
  expect(toast.text).toBe('two')
  vi.advanceTimersByTime(1000)
  expect(toast.text).toBe('')
})

test('report says why a request failed', () => {
  toast.report(new ApiError(503, 'unreachable', 'Patio'))
  expect(toast.text).toBe("Patio isn't responding")
})

test('report logs what is not the hub saying no: a bug', () => {
  const log = vi.spyOn(console, 'error').mockImplementation(() => {})
  const bug = new TypeError('x is undefined')
  toast.report(bug)
  expect(log).toHaveBeenCalledWith(bug)
  expect(toast.text).toBe('Something went wrong')
})

test('report can be passed around as a callback', () => {
  const { report } = toast
  report(new ApiError(0, 'network'))
  expect(toast.text).toBe("Can't reach the hub")
})
