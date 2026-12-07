import { afterEach, describe, expect, test, vi } from 'vitest'
import { ROTATE_MS, TOUCH_HOLDS_MS, shownFocus, shownGroup } from './focus.js'
import { focus } from './focus.svelte.js'

const group = (coordinator_uuid, transport = 'STOPPED') => ({ coordinator_uuid, transport })
const GROUPS = [group('PAT', 'PLAYING'), group('LR', 'PLAYING'), group('KIT')]

const shown = (over = {}) =>
  shownGroup({ groups: GROUPS, routeCoord: null, touched: null, nowMs: 0, isTV: false, ...over })

test('the route wins, over a touched group and the rotation', () => {
  expect(shown({ routeCoord: 'KIT', touched: { coord: 'LR', at: 0 } })).toBe('KIT')
})

test("a route to a group that isn't there falls through", () => {
  expect(shown({ routeCoord: 'GONE', touched: { coord: 'KIT', at: 0 } })).toBe('KIT')
})

test('a group touched within 3 minutes wins over the rotation', () => {
  const touched = { coord: 'KIT', at: 1000 }
  expect(shown({ touched, nowMs: 1000 + TOUCH_HOLDS_MS - 1 })).toBe('KIT')
  expect(TOUCH_HOLDS_MS).toBe(180000)
})

test('a touch older than 3 minutes gives way to the rotation', () => {
  const touched = { coord: 'KIT', at: 1000 }
  const nowMs = 1000 + TOUCH_HOLDS_MS
  expect(shown({ touched, nowMs })).toBe(shown({ nowMs }))
  expect(shown({ touched, nowMs })).not.toBe('KIT')
})

test('a touched group that has dissolved falls back to the rotation (Review Focus 5)', () => {
  expect(shown({ touched: { coord: 'DEN', at: 0 }, nowMs: 10 })).toBe('LR')
})

test('the TV ignores touch: it has no touch screen, and rotates', () => {
  expect(shown({ touched: { coord: 'KIT', at: 0 }, nowMs: 10, isTV: true })).toBe('LR')
})

test('the TV still follows the route', () => {
  expect(shown({ routeCoord: 'KIT', isTV: true })).toBe('KIT')
})

test('nothing playing, nothing touched, no route: null', () => {
  expect(shown({ groups: [group('LR'), group('PAT', 'PAUSED_PLAYBACK')] })).toBe(null)
  expect(shown({ groups: [] })).toBe(null)
  expect(shown({ groups: undefined })).toBe(null)
})

test('the rotation steps through the playing groups by coordinator, 20 s each', () => {
  expect(ROTATE_MS).toBe(20000)
  // PLAYING sorted by coordinator: LR, PAT.
  expect(shown({ nowMs: 0 })).toBe('LR')
  expect(shown({ nowMs: 19999 })).toBe('LR')
  expect(shown({ nowMs: 20000 })).toBe('PAT')
  expect(shown({ nowMs: 40000 })).toBe('LR')
  expect(shown({ nowMs: 20000 * 7 + 5 })).toBe('PAT')
})

describe('shownFocus: the group and why it is shown', () => {
  const why = (over = {}) =>
    shownFocus({ groups: GROUPS, routeCoord: null, touched: null, nowMs: 0, isTV: false, ...over })

  test('pinned by the route', () => {
    expect(why({ routeCoord: 'KIT' })).toEqual({ coord: 'KIT', pinned: true })
  })

  test('pinned by a recent touch', () => {
    expect(why({ touched: { coord: 'KIT', at: 0 }, nowMs: 10 })).toEqual({
      coord: 'KIT',
      pinned: true,
    })
  })

  test("not pinned when it is the rotation's turn, the TV's touch ignored or not", () => {
    expect(why({ nowMs: 20000 })).toEqual({ coord: 'PAT', pinned: false })
    expect(why({ touched: { coord: 'KIT', at: 0 }, nowMs: 10, isTV: true })).toEqual({
      coord: 'LR',
      pinned: false,
    })
  })

  test('nothing shown', () => {
    expect(why({ groups: [] })).toEqual({ coord: null, pinned: false })
  })

  test('shownGroup is its coord', () => {
    for (const over of [{ routeCoord: 'KIT' }, { nowMs: 20000 }, { groups: [] }]) {
      expect(shown(over)).toBe(why(over).coord)
    }
  })
})

afterEach(() => {
  focus.reset()
  vi.useRealTimers()
})

test('focus.touch remembers the group and when', () => {
  vi.useFakeTimers({ now: 5000 })
  expect(focus.touched).toBe(null)
  focus.touch('PAT')
  expect(focus.touched).toEqual({ coord: 'PAT', at: 5000 })
})

test('focus.isTV is false off the TV (jsdom is no Tizen)', () => {
  expect(focus.isTV).toBe(false)
})
