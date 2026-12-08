import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home, track } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
import { display } from '../lib/display.svelte.js'
import { toast as appToast } from '../lib/toast.svelte.js'
import Queue from './Queue.svelte'

vi.mock('../lib/api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getQueue: vi.fn(),
  playFromQueue: vi.fn(),
  moveInQueue: vi.fn(),
  removeFromQueue: vi.fn(),
  clearQueue: vi.fn(),
}))

const item = (index, title, artist = null, duration_s = null) => ({
  index,
  title,
  artist,
  art_url: null,
  duration_s,
})
const A = (index) => item(index, 'Track A', 'Artist A', 192) // 3:12
const B = (index) => item(index, 'Track B', 'Artist B', 206) // 3:26
const C = (index) => item(index, 'Track C', null, 324) // 5:24
const QUEUE = [A(0), B(1), C(2)]

let target
let component
let live

async function render(coord = 'PAT', state = home(), { sentAt = null } = {}) {
  live = fakeLive(state, { sentAt })
  component = mount(Queue, { target, props: { live, coord } })
  await settle()
}

/** Let pending requests resolve and the page redraw. */
async function settle() {
  for (let i = 0; i < 3; i += 1) await new Promise((resolve) => setTimeout(resolve, 0))
  flushSync()
}

const rows = () => [...target.querySelectorAll('li')]
const labelled = (label) => target.querySelector(`[aria-label="${label}"]`)
const editKey = () => labelled('Edit queue')
/** Press EDIT: each row gets its move and remove keys. */
const edit = () => click(editKey())
const button = (text) =>
  [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === text)
const toast = () => appToast.text // App.svelte shows it

function click(element) {
  element.click()
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
  appToast.clear()
  display.reset()
  api.getQueue.mockReset().mockResolvedValue(QUEUE)
  for (const change of ['playFromQueue', 'moveInQueue', 'removeFromQueue', 'clearQueue']) {
    api[change].mockReset().mockResolvedValue(null)
  }
})

/** Leave the page, as navigating away does. */
function leave() {
  unmount(component)
  component = null
}

afterEach(() => {
  if (component) unmount(component)
  target.remove()
  vi.restoreAllMocks()
  vi.useRealTimers()
  display.reset()
})

describe('the list', () => {
  test("the group's name; a row per track on a panel: number, title, artist, length", async () => {
    await render('LR')
    expect(api.getQueue).toHaveBeenCalledWith('LR')
    expect(target.querySelector('h1').textContent).toBe('Queue')
    expect(target.textContent).toContain('Living Room + Den + Kitchen')
    expect(rows().length).toBe(3)
    const [a, , c] = rows()
    expect(a.closest('.panel')).not.toBeNull()
    expect(a.querySelector('.num').textContent).toBe('01')
    expect(a.querySelector('.title').textContent).toBe('Track A')
    expect(a.querySelector('.artist').textContent).toBe('Artist A')
    expect(a.querySelector('.length').textContent).toBe('3:12')
    expect(c.querySelector('.num').textContent).toBe('03')
    expect(c.querySelector('.artist')).toBeNull()
    expect(c.querySelector('.length').textContent).toBe('5:24')
  })

  test('a track of unknown length shows none', async () => {
    api.getQueue.mockResolvedValue([A(0), item(1, 'Track B', 'Artist B', null)])
    await render()
    expect(rows()[0].querySelector('.length').textContent).toBe('3:12')
    expect(rows()[1].querySelector('.length')).toBeNull()
  })

  test('move up is off for the first track, move down for the last', async () => {
    await render()
    edit()
    expect(labelled('Move Track A up').disabled).toBe(true)
    expect(labelled('Move Track A down').disabled).toBe(false)
    expect(labelled('Move Track B up').disabled).toBe(false)
    expect(labelled('Move Track C down').disabled).toBe(true)
  })

  test('an empty queue says so, and Clear queue and EDIT are off', async () => {
    api.getQueue.mockResolvedValue([])
    await render()
    expect(target.textContent).toContain('The queue is empty')
    expect(labelled('Clear queue').disabled).toBe(true)
    expect(editKey().disabled).toBe(true)
  })

  test('a queue that fails to load says why, and can be tried again', async () => {
    api.getQueue.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Patio'))
    await render()
    expect(target.textContent).toContain("Patio isn't responding")
    click(button('Try again'))
    await settle()
    expect(rows().length).toBe(3)
  })

  test('a room that leads no group (a stale link): a message and a way back to Rooms', async () => {
    await render('KIT')
    expect(target.textContent).toContain('This group is gone')
    expect(target.querySelector('a[href="#/"]').textContent).toBe('Back to Rooms')
    expect(rows()).toEqual([])
  })
})

describe('changes', () => {
  test.each([
    ['Play from Track B', 'playFromQueue', ['PAT', 1]],
    ['Move Track B up', 'moveInQueue', ['PAT', 1, 0]],
    ['Move Track B down', 'moveInQueue', ['PAT', 1, 2]],
    ['Remove Track B', 'removeFromQueue', ['PAT', 1]],
  ])('%s goes to the coordinator, then the queue is read again', async (label, call, args) => {
    await render()
    edit()
    click(labelled(label))
    await settle()
    expect(api[call]).toHaveBeenCalledWith(...args)
    expect(api.getQueue).toHaveBeenCalledTimes(2)
  })

  test('the list shows the queue as read after the change', async () => {
    await render()
    edit()
    api.getQueue.mockResolvedValue([A(0), C(1)])
    click(labelled('Remove Track B'))
    await settle()
    expect(rows().map((row) => row.textContent.includes('Track B'))).toEqual([false, false])
    expect(rows().length).toBe(2)
  })

  test('a change that fails: a toast says why, and the queue is read again', async () => {
    api.moveInQueue.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    await render()
    edit()
    click(labelled('Move Track C up'))
    await settle()
    expect(toast()).toBe("Patio isn't responding")
    expect(api.getQueue).toHaveBeenCalledTimes(2)
  })

  test('one change at a time: taps while one is under way are ignored', async () => {
    const move = deferred()
    api.moveInQueue.mockReturnValue(move.promise)
    await render()
    edit()
    click(labelled('Move Track B up'))
    click(labelled('Remove Track A'))
    expect(api.removeFromQueue).not.toHaveBeenCalled()
    move.resolve(null)
    await settle()
    click(labelled('Remove Track A'))
    expect(api.removeFromQueue).toHaveBeenCalledWith('PAT', 0)
  })

  test('a change that ends after the page is gone: nothing is read or focused', async () => {
    const move = deferred()
    api.moveInQueue.mockReturnValue(move.promise)
    await render()
    edit()
    labelled('Move Track B up').focus()
    click(labelled('Move Track B up'))
    leave()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    move.resolve(null)
    await settle()
    expect(api.getQueue).toHaveBeenCalledOnce() // only when the page opened
    expect(focus).not.toHaveBeenCalled()
  })

  test('a change that fails after the page is gone is still toasted', async () => {
    const removal = deferred()
    api.removeFromQueue.mockReturnValue(removal.promise)
    await render()
    edit()
    click(labelled('Remove Track A'))
    leave()
    removal.reject(new ApiError(503, 'unreachable', 'Patio'))
    await settle()
    expect(toast()).toBe("Patio isn't responding")
  })

  test('a clear that ends after the page is gone focuses nothing', async () => {
    const clear = deferred()
    api.clearQueue.mockReturnValue(clear.promise)
    await render()
    click(labelled('Clear queue'))
    click(button('Clear'))
    leave()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    clear.resolve(null)
    await settle()
    expect(focus).not.toHaveBeenCalled()
  })

  test('from the keyboard, focus follows the track that moved', async () => {
    await render()
    edit()
    labelled('Move Track C up').focus()
    api.getQueue.mockResolvedValue([A(0), C(1), B(2)])
    click(labelled('Move Track C up'))
    await settle()
    expect(document.activeElement).toBe(labelled('Move Track C up'))

    api.getQueue.mockResolvedValue([C(0), A(1), B(2)])
    click(labelled('Move Track C up'))
    await settle()
    // At the top its "up" is off: focus goes to its "down".
    expect(document.activeElement).toBe(labelled('Move Track C down'))
  })

  test('from the keyboard, removing the last track puts focus on the new last one', async () => {
    await render()
    edit()
    labelled('Remove Track C').focus()
    api.getQueue.mockResolvedValue([A(0), B(1)])
    click(labelled('Remove Track C'))
    await settle()
    expect(document.activeElement).toBe(labelled('Remove Track B'))
  })
})

describe('clear', () => {
  test('asks first, in the page; Cancel asks nothing of the hub', async () => {
    const confirm = vi.spyOn(window, 'confirm')
    await render()
    click(labelled('Clear queue'))
    expect(confirm).not.toHaveBeenCalled()
    expect(target.textContent).toContain('Clear all 3 tracks from the queue?')
    expect(document.activeElement).toBe(button('Cancel'))
    click(button('Cancel'))
    await settle()
    expect(api.clearQueue).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(labelled('Clear queue'))
    expect(rows().length).toBe(3)
  })

  test('one track: the question says "1 track"', async () => {
    api.getQueue.mockResolvedValue([A(0)])
    await render()
    click(labelled('Clear queue'))
    expect(target.textContent).toContain('Clear 1 track from the queue?')
  })

  test('Escape cancels too', async () => {
    await render()
    click(labelled('Clear queue'))
    button('Cancel').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await settle()
    expect(labelled('Clear queue')).not.toBeNull()
    expect(api.clearQueue).not.toHaveBeenCalled()
  })

  test('confirmed, it clears the queue and reads it again', async () => {
    await render()
    click(labelled('Clear queue'))
    api.getQueue.mockResolvedValue([])
    click(button('Clear'))
    await settle()
    expect(api.clearQueue).toHaveBeenCalledWith('PAT')
    expect(rows()).toEqual([])
    expect(target.textContent).toContain('The queue is empty')
    expect(document.activeElement).toBe(target.querySelector('h1'))
  })
})

describe('a change made elsewhere', () => {
  const playing = (title, uri) => home({ patio: { transport: 'PLAYING', track: track({ title, uri }) } })

  test("the queue is read again when the group's track changes", async () => {
    await render('PAT', playing('Track A', 'x-file:a'))
    expect(api.getQueue).toHaveBeenCalledTimes(1)
    api.getQueue.mockResolvedValue([B(0), C(1)]) // the Sonos app changed the queue and played on
    live.set(playing('Track B', 'x-file:b'))
    await settle()
    expect(api.getQueue).toHaveBeenCalledTimes(2)
    expect(rows().length).toBe(2)
    expect(rows()[0].textContent).toContain('Track B')
  })

  test('the same track with another title (a stream) is a change too', async () => {
    await render('PAT', playing('Song 1', 'x-rincon-mp3radio://example.com/s'))
    live.set(playing('Song 2', 'x-rincon-mp3radio://example.com/s'))
    await settle()
    expect(api.getQueue).toHaveBeenCalledTimes(2)
  })

  test('other changes, or another group playing, do not read it again', async () => {
    await render('PAT', playing('Track A', 'x-file:a'))
    const state = playing('Track A', 'x-file:a')
    state.rooms.PAT.volume = 55
    state.groups[1].track = track({ title: 'Elsewhere', uri: 'x-file:e' }) // Living Room's group
    live.set(state)
    await settle()
    expect(api.getQueue).toHaveBeenCalledTimes(1)
  })

  test('an older read that answers last does not replace a newer one', async () => {
    const older = deferred()
    await render('PAT', playing('Track A', 'x-file:a'))
    api.getQueue.mockReturnValueOnce(older.promise).mockResolvedValueOnce([C(0)])
    live.set(playing('Track B', 'x-file:b'))
    await settle()
    live.set(playing('Track C', 'x-file:c'))
    await settle()
    older.resolve([A(0), B(1), C(2)])
    await settle()
    expect(rows().length).toBe(1)
    expect(rows()[0].textContent).toContain('Track C')
  })
})

describe('the track playing', () => {
  const at = (queue_position, extra = {}) => home({ patio: { queue_position, ...extra } })
  const playingRows = () => rows().filter((row) => row.classList.contains('playing'))

  test('its row (queue_position counts from 1) glows, with ▶, and is the current one', async () => {
    await render('PAT', at(2))
    expect(playingRows()).toEqual([rows()[1]])
    expect(rows()[1].querySelector('.mark')).not.toBeNull()
    expect(rows()[0].querySelector('.mark')).toBeNull()
    expect(labelled('Play from Track B').getAttribute('aria-current')).toBe('true')
    expect(labelled('Play from Track A').hasAttribute('aria-current')).toBe(false)
  })

  test('none while the queue is not the source', async () => {
    await render('PAT', at(null))
    expect(playingRows()).toEqual([])
    expect(target.querySelector('.mark')).toBeNull()
  })

  test('it follows the hub', async () => {
    await render('PAT', at(1))
    expect(playingRows()).toEqual([rows()[0]])
    live.set(at(3))
    flushSync()
    expect(playingRows()).toEqual([rows()[2]])
  })
})

describe('EDIT', () => {
  test('shows ▲ ▼ ✕ keys on each row, and hides them again', async () => {
    await render()
    expect(editKey().getAttribute('aria-pressed')).toBe('false')
    expect(target.querySelectorAll('[data-action="up"]').length).toBe(0)
    expect(labelled('Remove Track A')).toBeNull()

    edit()
    expect(editKey().getAttribute('aria-pressed')).toBe('true')
    for (const row of rows()) {
      const keys = ['up', 'down', 'remove'].map((a) => row.querySelector(`[data-action="${a}"]`))
      expect(keys.every((key) => key?.tagName === 'BUTTON')).toBe(true)
    }
    expect(labelled('Move Track B up')).not.toBeNull()
    expect(labelled('Move Track B down')).not.toBeNull()
    expect(labelled('Remove Track B')).not.toBeNull()

    edit()
    expect(editKey().getAttribute('aria-pressed')).toBe('false')
    expect(target.querySelectorAll('[data-action="remove"]').length).toBe(0)
  })

  test('the rows still play from where they are tapped', async () => {
    await render()
    edit()
    click(labelled('Play from Track C'))
    await settle()
    expect(api.playFromQueue).toHaveBeenCalledWith('PAT', 2)
  })

  test('a queue emptied in EDIT leaves EDIT: tracks that come back show no keys', async () => {
    await render('PAT', home({ patio: { track: track({ title: 'Track A', uri: 'x-file:a' }) } }))
    edit()
    api.getQueue.mockResolvedValue([])
    click(labelled('Remove Track A'))
    await settle()
    expect(editKey().disabled).toBe(true)
    expect(editKey().getAttribute('aria-pressed')).toBe('false')

    api.getQueue.mockResolvedValue(QUEUE) // the Sonos app queued more, and it played on
    live.set(home({ patio: { track: track({ title: 'Track B', uri: 'x-file:b' }) } }))
    await settle()
    expect(rows().length).toBe(3)
    expect(editKey().getAttribute('aria-pressed')).toBe('false')
    expect(target.querySelectorAll('[data-action="remove"]').length).toBe(0)
  })

  test('a read that fails leaves EDIT too', async () => {
    await render('PAT', home({ patio: { track: track({ title: 'Track A', uri: 'x-file:a' }) } }))
    edit()
    api.getQueue.mockRejectedValueOnce(new ApiError(503, 'unreachable', 'Patio'))
    live.set(home({ patio: { track: track({ title: 'Track B', uri: 'x-file:b' }) } }))
    await settle()
    expect(target.textContent).toContain("Patio isn't responding")
    click(button('Try again'))
    await settle()
    expect(rows().length).toBe(3)
    expect(editKey().getAttribute('aria-pressed')).toBe('false')
    expect(labelled('Remove Track A')).toBeNull()
  })

  test('off while the queue is read', async () => {
    const read = deferred()
    api.getQueue.mockReturnValue(read.promise)
    await render()
    expect(editKey().disabled).toBe(true)
    read.resolve(QUEUE)
    await settle()
    expect(editKey().disabled).toBe(false)
  })
})

describe("the display's context", () => {
  const LIVING = 'LIVING ROOM+DEN+KITCHEN'
  /** Living Room's group, at entry `queue_position` of its queue, `position_s` into it. */
  const at = (queue_position, position_s, extra = {}) =>
    home({
      living: {
        transport: 'PAUSED',
        queue_position,
        position_s,
        position_at: 1000,
        duration_s: [192, 206, 324][queue_position - 1] ?? null,
        ...extra,
      },
    })

  test('the rooms, the track playing of how many, and the time left', async () => {
    // The rest of Track B (206 − 6) and all of Track C (324): 524 s.
    await render('LR', at(2, 6))
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03', 'LEFT 0:08:44'])
  })

  test('on the last track, only its rest', async () => {
    await render('LR', at(3, 24))
    expect(display.context).toEqual([LIVING, 'TRACK 03 OF 03', 'LEFT 0:05:00'])
  })

  test('hours, as on a long queue', async () => {
    const long = [A(0), item(1, 'Long', null, 5400)]
    api.getQueue.mockResolvedValue(long)
    await render('LR', at(1, 62))
    // 130 s of Track A, then 5400: 1:32:10.
    expect(display.context).toEqual([LIVING, 'TRACK 01 OF 02', 'LEFT 1:32:10'])
  })

  test('a track after it of unknown length: no LEFT line', async () => {
    api.getQueue.mockResolvedValue([A(0), B(1), item(2, 'Track C', null, null)])
    await render('LR', at(2, 6))
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03'])
  })

  test("the track's own length or position unknown: no LEFT line", async () => {
    await render('LR', at(2, 6, { duration_s: null }))
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03'])
    live.set(at(2, null))
    flushSync()
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03'])
  })

  test('only the tracks after it count: one before it of unknown length is no matter', async () => {
    api.getQueue.mockResolvedValue([item(0, 'Track A', null, null), B(1), C(2)])
    await render('LR', at(2, 6))
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03', 'LEFT 0:08:44'])
  })

  test('while it plays, LEFT counts down', async () => {
    vi.useFakeTimers({ now: 5_000_000, toFake: ['Date', 'setInterval', 'clearInterval'] })
    await render('LR', at(2, 6, { transport: 'PLAYING' }))
    expect(display.context[2]).toBe('LEFT 0:08:44')
    vi.advanceTimersByTime(3000)
    flushSync()
    expect(display.context[2]).toBe('LEFT 0:08:41')
  })

  test.each([
    ['shuffle on', { shuffle: true }],
    ['repeat all', { repeat: 'all' }],
    ['repeat one', { repeat: 'one' }],
  ])('%s: what plays next is not the list, so no LEFT line', async (_, modes) => {
    await render('LR', at(2, 6, modes))
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03'])
  })

  test('shuffle and repeat turned off: LEFT again', async () => {
    await render('LR', at(2, 6, { shuffle: true, repeat: 'all' }))
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03'])
    live.set(at(2, 6, { shuffle: false, repeat: 'off' }))
    flushSync()
    expect(display.context).toEqual([LIVING, 'TRACK 02 OF 03', 'LEFT 0:08:44'])
  })

  test('paused, LEFT stands still', async () => {
    vi.useFakeTimers({ now: 5_000_000, toFake: ['Date', 'setInterval', 'clearInterval'] })
    await render('LR', at(2, 6))
    vi.advanceTimersByTime(5000)
    flushSync()
    expect(display.context[2]).toBe('LEFT 0:08:44')
  })

  test("a position past the track's length counts as its end", async () => {
    await render('LR', at(2, 250)) // Track B is 206 s: nothing of it left, then Track C's 324
    expect(display.context[2]).toBe('LEFT 0:05:24')
  })

  test("the hub's clock: a reading 10 s old when sent has run on 10 s", async () => {
    vi.useFakeTimers({ now: 5_000_000, toFake: ['Date', 'setInterval', 'clearInterval'] })
    // Read at 1000 (hub epoch s), sent at 1010: 16 s into Track B, 514 s left.
    await render('LR', at(2, 6, { transport: 'PLAYING' }), { sentAt: 1010 })
    expect(display.context[2]).toBe('LEFT 0:08:34')
    live.set(at(2, 6, { transport: 'PLAYING' }), { sentAt: 1000 }) // a fresh reading
    flushSync()
    expect(display.context[2]).toBe('LEFT 0:08:44')
  })

  describe('a queue the hub lists only in part (its first 1000 entries)', () => {
    const many = (n) => Array.from({ length: n }, (_, i) => item(i, `Track ${i + 1}`, null, 200))

    test('"OF 1000+", and no LEFT line', async () => {
      api.getQueue.mockResolvedValue(many(1000))
      await render('LR', at(3, 6, { duration_s: 200 }))
      expect(display.context).toEqual([LIVING, 'TRACK 03 OF 1000+'])
    })

    test('an entry past the list still has its number', async () => {
      api.getQueue.mockResolvedValue(many(1000))
      await render('LR', at(1500, 6, { duration_s: 200 }))
      expect(display.context).toEqual([LIVING, 'TRACK 1500 OF 1000+'])
    })

    test('the queue not the source: "1000+ TRACKS"; CLEAR asks about 1000+', async () => {
      api.getQueue.mockResolvedValue(many(1000))
      await render('PAT')
      expect(display.context).toEqual(['PATIO', '1000+ TRACKS'])
      click(labelled('Clear queue'))
      expect(target.textContent).toContain('Clear all 1000+ tracks from the queue?')
    })

    test('999 entries are the whole queue: LEFT as usual', async () => {
      api.getQueue.mockResolvedValue(many(999))
      await render('LR', at(999, 50, { duration_s: 200 }))
      expect(display.context).toEqual([LIVING, 'TRACK 999 OF 999', 'LEFT 0:02:30'])
    })

    test('from 100 entries the number column is wide enough for four digits', async () => {
      api.getQueue.mockResolvedValue(many(100))
      await render()
      expect(rows()[99].querySelector('.num').textContent).toBe('100')
      expect(rows().every((row) => row.querySelector('.num').classList.contains('wide'))).toBe(
        true,
      )
    })

    test('under 100, the narrow column', async () => {
      await render()
      expect(target.querySelector('.num.wide')).toBeNull()
    })
  })

  test('the queue not the source: how many tracks it holds', async () => {
    await render('PAT')
    expect(display.context).toEqual(['PATIO', '3 TRACKS'])
  })

  test('the hub moving on to another track is followed', async () => {
    await render('LR', at(2, 6))
    live.set(at(3, 0))
    flushSync()
    expect(display.context).toEqual([LIVING, 'TRACK 03 OF 03', 'LEFT 0:05:24'])
  })

  test('while the queue is read, or when it fails: the rooms alone', async () => {
    const read = deferred()
    api.getQueue.mockReturnValue(read.promise)
    await render('LR', at(2, 6))
    expect(display.context).toEqual([LIVING])
    read.reject(new ApiError(503, 'unreachable', 'Living Room'))
    await settle()
    expect(display.context).toEqual([LIVING])
  })

  test('none for a group that is gone, nor once the page goes', async () => {
    await render('KIT')
    expect(display.context).toBe(null)
    leave()
    await render('LR')
    expect(display.context).not.toBe(null)
    leave()
    expect(display.context).toBe(null)
  })
})
