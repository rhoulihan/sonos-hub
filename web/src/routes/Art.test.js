import { flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { reactive } from '../../test/reactive.svelte.js'
import Art from './Art.svelte'

let target
let component
let props

function render(src, glyph) {
  props = reactive({ src, glyph })
  component = mount(Art, { target, props })
  flushSync()
}

const img = () => target.querySelector('img')
const placeholder = () => target.querySelector('.blank')

function fire(type) {
  img().dispatchEvent(new Event(type))
  flushSync()
}

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
})

afterEach(() => {
  unmount(component)
  target.remove()
})

test('no art: the placeholder', () => {
  render(null)
  expect(img()).toBeNull()
  expect(placeholder()).not.toBeNull()
})

test('while the image loads, the placeholder shows, not a blank box', () => {
  render('http://192.168.1.21:1400/getaa?s=1&u=x')
  expect(img().getAttribute('src')).toBe('http://192.168.1.21:1400/getaa?s=1&u=x')
  expect(img().classList.contains('loading')).toBe(true)
  expect(placeholder()).not.toBeNull()
})

test('once loaded, the image alone', () => {
  render('http://example.com/a.jpg')
  fire('load')
  expect(img().classList.contains('loading')).toBe(false)
  expect(placeholder()).toBeNull()
})

test('an image that fails to load: the placeholder', () => {
  render('http://example.com/gone.jpg')
  fire('error')
  expect(img()).toBeNull()
  expect(placeholder()).not.toBeNull()
})

test('new art: the placeholder again until it loads', () => {
  render('http://example.com/a.jpg')
  fire('load')
  props.src = 'http://example.com/b.jpg'
  flushSync()
  expect(img().getAttribute('src')).toBe('http://example.com/b.jpg')
  expect(placeholder()).not.toBeNull()
  fire('load')
  expect(placeholder()).toBeNull()
})

test('new art after one that failed is tried', () => {
  render('http://example.com/gone.jpg')
  fire('error')
  props.src = 'http://example.com/b.jpg'
  flushSync()
  expect(img().getAttribute('src')).toBe('http://example.com/b.jpg')
})

test('a glyph of its own for a song or album (the default), a station, and Liked Songs', () => {
  const drawn = [undefined, 'note', 'radio', 'heart'].map((glyph) => {
    render(null, glyph)
    const svg = placeholder().innerHTML
    unmount(component)
    return svg
  })
  render(null) // for afterEach to unmount
  expect(drawn[0]).toBe(drawn[1])
  expect(new Set(drawn).size).toBe(3)
})

describe('on an https page (the installed app)', () => {
  beforeEach(() => vi.stubGlobal('location', { protocol: 'https:' }))
  afterEach(() => vi.unstubAllGlobals())

  test("http art comes through the hub's pass-through, not as mixed content", () => {
    render('http://192.168.1.21:1400/getaa?s=1&u=x')
    expect(img().getAttribute('src')).toBe(
      '/api/art?u=http%3A%2F%2F192.168.1.21%3A1400%2Fgetaa%3Fs%3D1%26u%3Dx',
    )
    fire('load')
    expect(placeholder()).toBeNull()
  })

  test('http art the hub refuses: the placeholder', () => {
    render('http://example.com/gone.jpg')
    fire('error')
    expect(img()).toBeNull()
    expect(placeholder()).not.toBeNull()
  })

  test('https art loads as it is', () => {
    render('https://i.scdn.co/image/example')
    expect(img().getAttribute('src')).toBe('https://i.scdn.co/image/example')
  })
})

test("art from Spotify or a station's site is fetched without telling it the hub's address", () => {
  render('https://i.scdn.co/image/example')
  expect(img().getAttribute('referrerpolicy')).toBe('no-referrer')
})
