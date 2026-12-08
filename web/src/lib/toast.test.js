import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiError } from './api.js'
import { holdMs, toast } from './toast.svelte.js'

beforeEach(() => {
  vi.useFakeTimers()
  toast.clear()
})

afterEach(() => {
  toast.clear()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const ERROR = new ApiError(503, 'unreachable', 'Patio')

describe('holdMs', () => {
  test('a notice holds at least 4 s', () => {
    expect(holdMs('Added Test FM')).toBe(4000)
    expect(holdMs('x'.repeat(60))).toBe(4000)
  })

  test('a longer one holds 3 s for each 60 characters', () => {
    expect(holdMs('x'.repeat(61))).toBe(6000)
    expect(holdMs('x'.repeat(121))).toBe(9000)
    expect(holdMs('x'.repeat(240))).toBe(12000)
  })
})

describe('a notice', () => {
  test('shows at once, as text and kind notice, for its hold time', () => {
    toast.show('Added Test FM')
    expect(toast.text).toBe('Added Test FM')
    expect(toast.kind).toBe('notice')
    vi.advanceTimersByTime(3999)
    expect(toast.text).toBe('Added Test FM')
    vi.advanceTimersByTime(1)
    expect(toast.text).toBe('')
    expect(toast.kind).toBe(null)
  })

  test('a long one holds longer', () => {
    const long = 'x'.repeat(130)
    toast.show(long)
    vi.advanceTimersByTime(8999)
    expect(toast.text).toBe(long)
    vi.advanceTimersByTime(1)
    expect(toast.text).toBe('')
  })
})

describe('the queue', () => {
  test('messages show in order, each for its own time', () => {
    toast.show('one')
    toast.show('two')
    toast.show('three')
    expect(toast.text).toBe('one')
    vi.advanceTimersByTime(4000)
    expect(toast.text).toBe('two')
    vi.advanceTimersByTime(4000)
    expect(toast.text).toBe('three')
    vi.advanceTimersByTime(4000)
    expect(toast.text).toBe('')
  })

  test('at most 5 wait: the oldest waiting is dropped', () => {
    toast.show('shown')
    for (const n of [1, 2, 3, 4, 5, 6, 7]) toast.show(`waiting ${n}`)
    const seen = [toast.text]
    for (let i = 0; i < 6; i++) {
      vi.advanceTimersByTime(4000)
      seen.push(toast.text)
    }
    expect(seen).toEqual([
      'shown',
      'waiting 3',
      'waiting 4',
      'waiting 5',
      'waiting 6',
      'waiting 7',
      '',
    ])
  })

  test('the same message as the one shown is dropped', () => {
    toast.show('again')
    const first = toast.message
    toast.show('again')
    expect(toast.message).toBe(first)
    vi.advanceTimersByTime(4000)
    expect(toast.text).toBe('')
  })

  test('the same message as the last one waiting is dropped', () => {
    toast.show('shown')
    toast.show('again')
    toast.show('again')
    vi.advanceTimersByTime(4000)
    expect(toast.text).toBe('again')
    vi.advanceTimersByTime(4000)
    expect(toast.text).toBe('')
  })

  test('the same text again after another, or as another kind, is kept', () => {
    toast.show('one')
    toast.show('two')
    vi.advanceTimersByTime(4000) // 'two' is shown
    toast.show('one')
    toast.show('one', 'error')
    const seen = [toast.text]
    for (let i = 0; i < 2; i++) {
      vi.advanceTimersByTime(4000)
      seen.push(`${toast.text}:${toast.kind}`)
    }
    expect(seen).toEqual(['two', 'one:notice', 'one:error'])
  })

  test('each message shown is a new one', () => {
    toast.show('one')
    const first = toast.message
    vi.advanceTimersByTime(4000)
    toast.show('one')
    expect(toast.message).not.toBe(first)
  })
})

describe('an error', () => {
  test('report shows why a request failed, as kind error', () => {
    toast.report(ERROR)
    expect(toast.text).toBe("Patio isn't responding")
    expect(toast.kind).toBe('error')
  })

  test('holds until dismissed when nothing waits', () => {
    toast.report(ERROR)
    vi.advanceTimersByTime(60 * 60 * 1000)
    expect(toast.text).toBe("Patio isn't responding")
    toast.dismiss()
    expect(toast.text).toBe('')
  })

  test('holds its time, then gives way to one waiting', () => {
    toast.report(ERROR)
    toast.show('Added Test FM')
    vi.advanceTimersByTime(3999)
    expect(toast.kind).toBe('error')
    vi.advanceTimersByTime(1)
    expect(toast.text).toBe('Added Test FM')
  })

  test('once held its time, a newer message replaces it at once', () => {
    toast.report(ERROR)
    vi.advanceTimersByTime(10000)
    toast.show('Added Test FM')
    expect(toast.text).toBe('Added Test FM')
  })

  test('dismiss shows the next one waiting at once', () => {
    toast.report(ERROR)
    toast.show('next')
    toast.dismiss()
    expect(toast.text).toBe('next')
  })

  test('show can say a message is an error', () => {
    toast.show("Patio didn't accept that name", 'error')
    expect(toast.kind).toBe('error')
  })
})

test('dismiss with nothing shown does nothing', () => {
  toast.dismiss()
  expect(toast.text).toBe('')
})

test('clear empties the queue, and nothing shows later', () => {
  toast.show('one')
  toast.show('two')
  toast.clear()
  expect(toast.text).toBe('')
  vi.advanceTimersByTime(10000)
  expect(toast.text).toBe('')
})

test('report logs what is not the hub saying no: a bug', () => {
  const log = vi.spyOn(console, 'error').mockImplementation(() => {})
  const bug = new TypeError('x is undefined')
  toast.report(bug)
  expect(log).toHaveBeenCalledWith(bug)
  expect(toast.text).toBe('Something went wrong')
})

test('report and show can be passed around as callbacks', () => {
  const { report, show } = toast
  report(new ApiError(0, 'network'))
  expect(toast.text).toBe("Can't reach the hub")
  toast.clear()
  show('Saved')
  expect(toast.text).toBe('Saved')
})

describe('under a form (display.openForm)', () => {
  test('cover: an error that has held its time goes; the message still shown is covered', () => {
    toast.report(ERROR)
    vi.advanceTimersByTime(4000) // held its time, nothing waiting: it stays, until now
    expect(toast.cover()).toBe(null)
    expect(toast.text).toBe('')

    toast.report(ERROR)
    const shown = toast.message
    vi.advanceTimersByTime(1000) // not yet held its time: it stays, covered
    expect(toast.cover()).toBe(shown)
    expect(toast.message).toBe(shown)
  })

  test('the covered message said again is news: it shows anew, for its time again', () => {
    toast.report(ERROR)
    const covered = toast.cover()
    vi.advanceTimersByTime(3000)
    toast.report(ERROR)
    expect(toast.message).not.toBe(covered)
    expect(toast.message).toMatchObject({ text: "Patio isn't responding", kind: 'error' })
    expect(toast.message.at).toBe(covered.at + 3000)
  })

  test('uncovered (the form closed), the same message is dropped again', () => {
    toast.report(ERROR)
    const covered = toast.cover()
    toast.uncover()
    toast.report(ERROR)
    expect(toast.message).toBe(covered)
  })

  test('renew: the same message as the one shown, said again on purpose, shows anew', () => {
    toast.report(ERROR)
    const first = toast.message
    toast.report(ERROR, { renew: true })
    expect(toast.message).not.toBe(first)
    const shown = toast.message
    toast.show('Saved')
    toast.show('Saved', 'notice', { renew: true }) // the last one waiting: dropped, as ever
    expect(toast.message).toBe(shown)
  })

})
