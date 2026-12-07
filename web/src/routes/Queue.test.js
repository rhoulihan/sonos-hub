import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { fakeLive } from '../../test/fake-live.svelte.js'
import { deferred, home, track } from '../../test/home.js'
import * as api from '../lib/api.js'
import { ApiError } from '../lib/api.js'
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

const item = (index, title, artist = null, art_url = null) => ({ index, title, artist, art_url })
const A = (index) => item(index, 'Track A', 'Artist A', 'http://example.com/a.jpg')
const B = (index) => item(index, 'Track B', 'Artist B')
const C = (index) => item(index, 'Track C')
const QUEUE = [A(0), B(1), C(2)]

let target
let component
let live

async function render(coord = 'PAT', state = home()) {
  live = fakeLive(state)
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
})

describe('the list', () => {
  test("the group's name, and a row per track: number, title, artist and art", async () => {
    await render('LR')
    expect(api.getQueue).toHaveBeenCalledWith('LR')
    expect(target.querySelector('h1').textContent).toBe('Queue')
    expect(target.textContent).toContain('Living Room + Den + Kitchen')
    expect(rows().length).toBe(3)
    const [a, , c] = rows()
    expect(a.textContent).toContain('1')
    expect(a.textContent).toContain('Track A')
    expect(a.textContent).toContain('Artist A')
    expect(a.querySelector('img').getAttribute('src')).toBe('http://example.com/a.jpg')
    expect(c.textContent).toContain('3')
    expect(c.querySelector('img')).toBeNull() // a placeholder instead
  })

  test('move up is off for the first track, move down for the last', async () => {
    await render()
    expect(labelled('Move Track A up').disabled).toBe(true)
    expect(labelled('Move Track A down').disabled).toBe(false)
    expect(labelled('Move Track B up').disabled).toBe(false)
    expect(labelled('Move Track C down').disabled).toBe(true)
  })

  test('an empty queue says so, and Clear queue is off', async () => {
    api.getQueue.mockResolvedValue([])
    await render()
    expect(target.textContent).toContain('The queue is empty')
    expect(button('Clear queue').disabled).toBe(true)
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
    click(labelled(label))
    await settle()
    expect(api[call]).toHaveBeenCalledWith(...args)
    expect(api.getQueue).toHaveBeenCalledTimes(2)
  })

  test('the list shows the queue as read after the change', async () => {
    await render()
    api.getQueue.mockResolvedValue([A(0), C(1)])
    click(labelled('Remove Track B'))
    await settle()
    expect(rows().map((row) => row.textContent.includes('Track B'))).toEqual([false, false])
    expect(rows().length).toBe(2)
  })

  test('a change that fails: a toast says why, and the queue is read again', async () => {
    api.moveInQueue.mockRejectedValue(new ApiError(503, 'unreachable', 'Patio'))
    await render()
    click(labelled('Move Track C up'))
    await settle()
    expect(toast()).toBe("Patio isn't responding")
    expect(api.getQueue).toHaveBeenCalledTimes(2)
  })

  test('one change at a time: taps while one is under way are ignored', async () => {
    const move = deferred()
    api.moveInQueue.mockReturnValue(move.promise)
    await render()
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
    click(button('Clear queue'))
    click(button('Clear'))
    leave()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    clear.resolve(null)
    await settle()
    expect(focus).not.toHaveBeenCalled()
  })

  test('from the keyboard, focus follows the track that moved', async () => {
    await render()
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
    click(button('Clear queue'))
    expect(confirm).not.toHaveBeenCalled()
    expect(target.textContent).toContain('Clear all 3 tracks from the queue?')
    expect(document.activeElement).toBe(button('Cancel'))
    click(button('Cancel'))
    await settle()
    expect(api.clearQueue).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(button('Clear queue'))
    expect(rows().length).toBe(3)
  })

  test('one track: the question says "1 track"', async () => {
    api.getQueue.mockResolvedValue([A(0)])
    await render()
    click(button('Clear queue'))
    expect(target.textContent).toContain('Clear 1 track from the queue?')
  })

  test('Escape cancels too', async () => {
    await render()
    click(button('Clear queue'))
    button('Cancel').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await settle()
    expect(button('Clear queue')).toBeDefined()
    expect(api.clearQueue).not.toHaveBeenCalled()
  })

  test('confirmed, it clears the queue and reads it again', async () => {
    await render()
    click(button('Clear queue'))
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
