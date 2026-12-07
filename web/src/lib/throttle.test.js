import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createThrottle } from './throttle.svelte.js'

let sent
let send // resolves after `delay` ms, as a request to the hub would
let delay

beforeEach(() => {
  vi.useFakeTimers()
  sent = []
  delay = 10
  send = vi.fn(
    (value) =>
      new Promise((resolve) => {
        sent.push(value)
        setTimeout(resolve, delay)
      }),
  )
})

afterEach(() => {
  vi.useRealTimers()
})

test('the first value goes at once', () => {
  const throttle = createThrottle(send, 150)
  throttle.push(30)
  expect(sent).toEqual([30])
})

test('values within the interval collapse to the latest, sent when it ends', async () => {
  const throttle = createThrottle(send, 150)
  throttle.push(30)
  throttle.push(31)
  throttle.push(32)
  throttle.push(33)
  await vi.advanceTimersByTimeAsync(149)
  expect(sent).toEqual([30])
  await vi.advanceTimersByTimeAsync(1)
  expect(sent).toEqual([30, 33])
})

test('at most one send every interval while values keep coming', async () => {
  const throttle = createThrottle(send, 150)
  for (let t = 0; t < 1000; t += 10) {
    throttle.push(t)
    await vi.advanceTimersByTimeAsync(10)
  }
  await vi.advanceTimersByTimeAsync(1000)
  expect(sent.length).toBeLessThanOrEqual(Math.ceil(1000 / 150) + 1)
  expect(sent.at(-1)).toBe(990) // the last value is always sent
})

test('one request at a time: a slow send holds the next back until it settles', async () => {
  delay = 400
  const throttle = createThrottle(send, 150)
  throttle.push(30)
  throttle.push(40)
  await vi.advanceTimersByTimeAsync(399)
  expect(sent).toEqual([30])
  await vi.advanceTimersByTimeAsync(1)
  expect(sent).toEqual([30, 40])
})

test('a value after a quiet spell goes at once', async () => {
  const throttle = createThrottle(send, 150)
  throttle.push(30)
  await vi.advanceTimersByTimeAsync(1000)
  throttle.push(50)
  expect(sent).toEqual([30, 50])
})

test('busy from the first push until the last send has settled', async () => {
  const throttle = createThrottle(send, 150)
  expect(throttle.busy).toBe(false)
  throttle.push(30)
  throttle.push(35)
  expect(throttle.busy).toBe(true)
  await vi.advanceTimersByTimeAsync(150) // 35 goes now
  expect(throttle.busy).toBe(true)
  await vi.advanceTimersByTimeAsync(300)
  expect(throttle.busy).toBe(false)
  expect(sent).toEqual([30, 35])
})

test('a failed send is reported and the next value still goes', async () => {
  const onerror = vi.fn()
  const error = new Error('unreachable')
  send.mockImplementationOnce(async () => {
    throw error
  })
  const throttle = createThrottle(send, 150, onerror)
  throttle.push(30)
  throttle.push(40)
  await vi.advanceTimersByTimeAsync(1000)
  expect(onerror).toHaveBeenCalledWith(error)
  expect(sent).toEqual([40])
  expect(throttle.busy).toBe(false)
})

test('dispose sends a waiting value at once, without waiting out the interval', async () => {
  const throttle = createThrottle(send, 150)
  throttle.push(30)
  throttle.push(40)
  await vi.advanceTimersByTimeAsync(20) // 30 has settled; 40 waits for the interval
  expect(sent).toEqual([30])
  throttle.dispose()
  await vi.advanceTimersByTimeAsync(0)
  expect(sent).toEqual([30, 40])
})

test('dispose with a send in flight: the waiting value follows it, then nothing waits', async () => {
  delay = 100
  const throttle = createThrottle(send, 150)
  throttle.push(30)
  throttle.push(40)
  throttle.dispose()
  await vi.advanceTimersByTimeAsync(100)
  expect(sent).toEqual([30, 40])
  await vi.advanceTimersByTimeAsync(100)
  expect(throttle.busy).toBe(false)
})

test('errors after dispose are not reported', async () => {
  const onerror = vi.fn()
  send.mockImplementation(async () => {
    throw new Error('unreachable')
  })
  const throttle = createThrottle(send, 150, onerror)
  throttle.push(30)
  throttle.dispose()
  await vi.advanceTimersByTimeAsync(1000)
  expect(send).toHaveBeenCalledOnce()
  expect(onerror).not.toHaveBeenCalled()
})
