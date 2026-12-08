import { flushSync } from 'svelte'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { watch } from '../../test/watch.svelte.js'
import { trackPosition } from './dots/beat.js'
import { createLive as create } from './live.svelte.js'

let socks

class WS {
  constructor(url) {
    this.url = url
    this.closed = false
    socks.push(this)
  }
  close() {
    this.closed = true
  }
}

const message = (sock, msg) => sock.onmessage({ data: JSON.stringify(msg) })

// Every store a test makes is closed after it: each listens on the one jsdom document.
let lives = []
function createLive(options) {
  const live = create(options)
  lives.push(live)
  return live
}

beforeEach(() => {
  vi.useFakeTimers()
  socks = []
})

afterEach(() => {
  for (const live of lives) live.close()
  lives = []
  vi.useRealTimers()
  delete document.visibilityState // back to jsdom's own
})

/** The page goes to the background or comes back, as a phone's screen does. */
function setVisibility(value) {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => value })
  document.dispatchEvent(new Event('visibilitychange'))
}

test('connects to the url, starting disconnected with no state', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  expect(socks.map((s) => s.url)).toEqual(['ws://x/ws'])
  expect(live.connected).toBe(false)
  expect(live.state).toBe(null)
})

test('reconnects with backoff and resets after open', () => {
  createLive({ url: 'ws://x/ws', WebSocketImpl: WS, backoff: [1000, 2000] })
  socks[0].onclose()
  vi.advanceTimersByTime(999)
  expect(socks.length).toBe(1)
  vi.advanceTimersByTime(1)
  expect(socks.length).toBe(2)
  socks[1].onclose()
  vi.advanceTimersByTime(2000)
  expect(socks.length).toBe(3)
  socks[2].onopen()
  socks[2].onclose()
  vi.advanceTimersByTime(1000)
  expect(socks.length).toBe(4)
})

test('default backoff is 1 s, 2 s, 5 s, then 10 s forever', () => {
  createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  const delays = []
  for (let i = 0; i < 5; i++) {
    socks.at(-1).onclose()
    let waited = 0
    const before = socks.length
    while (socks.length === before) {
      vi.advanceTimersByTime(500)
      waited += 500
    }
    delays.push(waited)
  }
  expect(delays).toEqual([1000, 2000, 5000, 10000, 10000])
})

test('connected follows open and close', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  socks[0].onopen()
  expect(live.connected).toBe(true)
  socks[0].onclose()
  expect(live.connected).toBe(false)
})

test('reconnecting: not while the first attempt is under way, only once one failed or dropped', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS, backoff: [1000] })
  expect(live.reconnecting).toBe(false) // first load: no banner flash
  socks[0].onclose() // the first attempt failed
  expect(live.reconnecting).toBe(true)
  vi.advanceTimersByTime(1000)
  expect(live.reconnecting).toBe(true) // still true while the retry is under way
  socks[1].onopen()
  expect(live.reconnecting).toBe(false)
  socks[1].onclose() // an open socket dropped
  expect(live.reconnecting).toBe(true)
})

test('a first connection that opens is never reconnecting', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  const reconnecting = watch(() => live.reconnecting)
  socks[0].onopen()
  flushSync()
  expect(reconnecting.seen).toEqual([false])
  reconnecting.stop()
})

test('state replaced on message', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  socks[0].onopen()
  message(socks[0], { type: 'state', state: { rooms: { a: 1 }, groups: [] } })
  expect(live.state.rooms.a).toBe(1)
  message(socks[0], { type: 'state', state: { rooms: { b: 2 }, groups: [] } })
  expect(live.state.rooms).toEqual({ b: 2 }) // wholesale, not merged
})

test('a state message keeps when the hub sent it (now) and when it came (this clock)', () => {
  vi.setSystemTime(50000)
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  expect(live.sentAt).toBe(null)
  expect(live.receivedAtMs).toBe(null)
  message(socks[0], { type: 'state', now: 1700000010.5, state: { rooms: {}, groups: [] } })
  expect(live.sentAt).toBe(1700000010.5)
  expect(live.receivedAtMs).toBe(50000)
})

test('a state message without now (an older hub): sentAt null, so its readings are age 0', () => {
  vi.setSystemTime(50000)
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  const group = { transport: 'PLAYING', position_s: 10, position_at: 1000.0, duration_s: 200 }
  message(socks[0], { type: 'state', now: 1003, state: { rooms: {}, groups: [group] } })
  message(socks[0], { type: 'state', state: { rooms: {}, groups: [group] } })
  expect(live.sentAt).toBe(null)
  // Age 0 at receipt: the position is position_s, not position_s + (now - position_at).
  expect(trackPosition(group, live.sentAt, live.receivedAtMs, 50000)).toBe(10)
  expect(trackPosition(group, live.sentAt, live.receivedAtMs, 52000)).toBe(12)
})

test('a ping leaves when the state was sent alone', () => {
  vi.setSystemTime(50000)
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  message(socks[0], { type: 'state', now: 1003, state: { rooms: {}, groups: [] } })
  vi.setSystemTime(60000)
  message(socks[0], { type: 'ping', now: 1013 })
  expect([live.sentAt, live.receivedAtMs]).toEqual([1003, 50000])
})

test('messages of another type leave the state alone', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  message(socks[0], { type: 'state', state: { rooms: { a: 1 }, groups: [] } })
  message(socks[0], { type: 'something-else', state: { rooms: {} } })
  expect(live.state.rooms.a).toBe(1)
})

test('the state survives a reconnect until a new snapshot arrives', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS, backoff: [1000] })
  message(socks[0], { type: 'state', state: { rooms: { a: 1 }, groups: [] } })
  socks[0].onclose()
  vi.advanceTimersByTime(1000)
  expect(live.state.rooms.a).toBe(1)
  message(socks[1], { type: 'state', state: { rooms: { a: 2 }, groups: [] } })
  expect(live.state.rooms.a).toBe(2)
})

test('a component sees connected and state change', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  const connected = watch(() => live.connected)
  const volume = watch(() => live.state?.rooms.a.volume)
  const reconnecting = watch(() => live.reconnecting)
  socks[0].onopen()
  message(socks[0], { type: 'state', state: { rooms: { a: { volume: 10 } }, groups: [] } })
  flushSync()
  message(socks[0], { type: 'state', state: { rooms: { a: { volume: 20 } }, groups: [] } })
  flushSync()
  socks[0].onclose()
  flushSync()
  expect(connected.seen).toEqual([false, true, false])
  expect(volume.seen).toEqual([undefined, 10, 20])
  expect(reconnecting.seen).toEqual([false, true])
  connected.stop()
  volume.stop()
  reconnecting.stop()
})

test('close() closes the socket and stops reconnecting', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS, backoff: [1000] })
  socks[0].onopen()
  live.close()
  expect(socks[0].closed).toBe(true)
  expect(live.connected).toBe(false)
  socks[0].onclose?.() // the browser's close event, arriving later
  vi.advanceTimersByTime(60_000)
  expect(socks.length).toBe(1)
  expect(live.reconnecting).toBe(false)
})

test('close() cancels a pending reconnect', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS, backoff: [1000] })
  socks[0].onclose()
  live.close()
  expect(live.reconnecting).toBe(false)
  vi.advanceTimersByTime(60_000)
  expect(socks.length).toBe(1)
})

test('a socket that cannot be built is retried like a closed one', () => {
  let failures = 1
  class Flaky extends WS {
    constructor(url) {
      if (failures-- > 0) throw new SyntaxError('bad url')
      super(url)
    }
  }
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: Flaky, backoff: [1000] })
  expect(socks.length).toBe(0)
  expect(live.reconnecting).toBe(true)
  vi.advanceTimersByTime(1000)
  expect(socks.length).toBe(1)
})

test('any message is a sign of life; 45 s of silence and the socket is replaced at once', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  socks[0].onopen()
  message(socks[0], { type: 'state', state: { rooms: { a: 1 }, groups: [] } })
  vi.advanceTimersByTime(44_000)
  message(socks[0], { type: 'ping' })
  vi.advanceTimersByTime(44_000)
  expect(socks.length).toBe(1)

  vi.advanceTimersByTime(1_000) // 45 s since the ping: the connection is dead, not the house
  expect(socks[0].closed).toBe(true)
  expect(socks.length).toBe(2)
  expect(live.connected).toBe(false)
  expect(live.reconnecting).toBe(true)
  expect(live.state.rooms.a).toBe(1) // kept until the new socket's snapshot

  socks[0].onclose?.() // the dead socket's close, arriving late, starts nothing
  vi.advanceTimersByTime(10_000)
  expect(socks.length).toBe(2)
  socks[1].onopen()
  expect(live.reconnecting).toBe(false)
})

test('a ping leaves the state alone', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  message(socks[0], { type: 'state', state: { rooms: { a: 1 }, groups: [] } })
  message(socks[0], { type: 'ping' })
  expect(live.state.rooms).toEqual({ a: 1 })
})

test('back on the page with no socket open: reconnects at once, not at the next retry', () => {
  createLive({ url: 'ws://x/ws', WebSocketImpl: WS, backoff: [10_000] })
  socks[0].onopen()
  setVisibility('hidden')
  socks[0].onclose() // dropped while the phone slept
  expect(socks.length).toBe(1)
  setVisibility('visible')
  expect(socks.length).toBe(2)
  vi.advanceTimersByTime(10_000)
  expect(socks.length).toBe(2) // the pending retry was cancelled
})

test('back on the page with the socket open: it is kept', () => {
  createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  socks[0].onopen()
  setVisibility('hidden')
  setVisibility('visible')
  expect(socks.length).toBe(1)
  expect(socks[0].closed).toBe(false)
})

test('after close(), coming back to the page and silence do nothing', () => {
  const live = createLive({ url: 'ws://x/ws', WebSocketImpl: WS })
  live.close()
  setVisibility('visible')
  vi.advanceTimersByTime(120_000)
  expect(socks.length).toBe(1)
})
