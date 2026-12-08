import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { home } from '../test/home.js'
import App from './App.svelte'
import { display } from './lib/display.svelte.js'
import { focus } from './lib/focus.svelte.js'
import { toast } from './lib/toast.svelte.js'

// The hub's socket, played by the test.
let sockets
class FakeSocket {
  constructor(url) {
    this.url = url
    sockets.push(this)
  }
  close() {}
}

let target
let component

function send(state) {
  sockets[0].onopen?.()
  sockets[0].onmessage({ data: JSON.stringify({ type: 'state', now: 1000, state }) })
  flushSync()
}

function render(hash = '#/', state = home()) {
  location.hash = hash
  component = mount(App, { target })
  flushSync()
  send(state)
}

const nav = () => target.querySelector('nav')
const key = (name) =>
  [...nav().querySelectorAll('button')].find((b) => b.textContent.trim() === name)
const lit = (name) => key(name).querySelector('.led').classList.contains('on')

beforeEach(() => {
  vi.useFakeTimers({
    toFake: ['Date', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'],
  })
  sockets = []
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('requestAnimationFrame', () => 1)
  vi.stubGlobal('cancelAnimationFrame', () => {})
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('[]', { headers: { 'Content-Type': 'application/json' } })),
  )
  focus.reset()
  display.reset()
  toast.clear()
  target = document.createElement('div')
  document.body.append(target)
})

afterEach(() => {
  if (component) unmount(component)
  component = null
  target.remove()
  location.hash = ''
  focus.reset()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

test('the display comes first, pinned above the page', () => {
  render()
  const display = target.querySelector('.display')
  expect(display).toBeTruthy()
  expect(display.compareDocumentPosition(target.querySelector('main'))).toBe(
    Node.DOCUMENT_POSITION_FOLLOWING,
  )
})

test("the select LED lights on the strip of the group the display shows", () => {
  render()
  const selected = () =>
    [...target.querySelectorAll('article')].map((strip) =>
      strip.querySelector('.sel .led').classList.contains('on'),
    )
  expect(selected()).toEqual([false, false]) // nothing playing or touched: the idle screens
  focus.touch('PAT')
  flushSync()
  expect(selected()).toEqual([false, true]) // Living Room + Den + Kitchen, then Patio
})

describe('the selector keys', () => {
  /** The legends of the display's keys, in order. */
  const displayKeys = () =>
    [...target.querySelectorAll('.display button')].map((b) => b.textContent.trim())

  test('ROOMS, MUSIC, QUEUE and SETUP, in a nav', () => {
    render()
    expect([...nav().querySelectorAll('button')].map((b) => b.textContent.trim())).toEqual([
      'Rooms',
      'Music',
      'Queue',
      'Setup',
    ])
    expect(nav().getAttribute('aria-label')).toBe('Pages')
  })

  test("on the display's key row, before DISP and TAP", () => {
    render()
    expect(target.querySelector('.display').contains(nav())).toBe(true)
    expect(displayKeys()).toEqual(['Rooms', 'Music', 'Queue', 'Setup', 'Disp', 'Tap'])
  })

  test('no bar or column of their own: one nav, and nothing after the page', () => {
    render()
    expect(target.querySelectorAll('nav')).toHaveLength(1)
    const shell = target.querySelector('.shell')
    expect([...shell.children].map((child) => child.tagName)).toEqual(['DIV', 'MAIN'])
    expect(shell.firstElementChild.classList.contains('display')).toBe(true)
  })

  test('a form in the display keeps them: CANCEL and SAVE take the place of DISP and TAP', () => {
    render('#/settings')
    display.openForm({ title: 'RENAME PATIO', value: 'Patio', onSave() {} })
    flushSync()
    expect(displayKeys()).toEqual(['Rooms', 'Music', 'Queue', 'Setup', 'Cancel', 'Save'])
    expect(lit('Setup')).toBe(true)
    expect(key('Setup').getAttribute('aria-current')).toBe('page')
  })

  test.each([
    ['#/', 'Rooms'],
    ['#/pick/LR', 'Music'],
    ['#/queue/LR', 'Queue'],
    ['#/settings', 'Setup'],
  ])('on %s, %s has its LED lit and is the current page', (hash, name) => {
    render(hash)
    for (const other of ['Rooms', 'Music', 'Queue', 'Setup']) {
      expect(lit(other)).toBe(other === name)
      expect(key(other).getAttribute('aria-current')).toBe(other === name ? 'page' : null)
    }
  })

  test('nothing shown (nothing playing or touched): MUSIC and QUEUE are off', () => {
    render()
    expect(key('Music').disabled).toBe(true)
    expect(key('Queue').disabled).toBe(true)
    expect(key('Rooms').disabled).toBe(false)
    expect(key('Setup').disabled).toBe(false)
  })

  test('MUSIC and QUEUE go to the group last controlled', () => {
    render()
    focus.touch('PAT')
    flushSync()
    key('Music').click()
    expect(location.hash).toBe('#/pick/PAT')
    key('Queue').click()
    expect(location.hash).toBe('#/queue/PAT')
  })

  test('on a group page, MUSIC and QUEUE stay on its group', () => {
    render('#/queue/LR')
    focus.touch('PAT')
    flushSync()
    key('Music').click()
    expect(location.hash).toBe('#/pick/LR')
  })

  test('with nothing touched, the playing group the display rotates to', () => {
    vi.setSystemTime(40000) // the rotation's first turn: LR before PAT
    render('#/', home({ living: { transport: 'PLAYING' }, patio: { transport: 'PLAYING' } }))
    key('Music').click()
    expect(location.hash).toBe('#/pick/LR')
    key('Rooms').click() // off the group's page, where its group would win
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    vi.advanceTimersByTime(20000) // the next turn
    flushSync()
    key('Music').click()
    expect(location.hash).toBe('#/pick/PAT')
  })

  test('a touch on a group that dissolved no longer counts', () => {
    render()
    focus.touch('GONE')
    flushSync()
    expect(key('Music').disabled).toBe(true)
  })

  test("the display says a track change on the page's group, not on one rotating by", () => {
    const status = () => target.querySelector('.display [role=status]').textContent.trim()
    const playing = (title) =>
      home({ living: { transport: 'PLAYING', track: { ...home().groups[1].track, title } } })
    render('#/', playing('Example Song')) // shown by the rotation
    send(playing('Next Song'))
    expect(status()).toBe('')
    unmount(component)
    component = null
    sockets = []
    render('#/queue/LR', playing('Example Song')) // shown by the page
    send(playing('Next Song'))
    expect(status()).toBe('Now playing: Next Song in Living Room + Den + Kitchen')
  })

  test('ROOMS and SETUP go to their pages', () => {
    render('#/settings')
    key('Rooms').click()
    expect(location.hash).toBe('#/')
    key('Setup').click()
    expect(location.hash).toBe('#/settings')
  })
})
