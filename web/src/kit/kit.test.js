import { createRawSnippet, flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import Key from './Key.svelte'
import Led from './Led.svelte'
import Panel from './Panel.svelte'
import Rack from './Rack.svelte'
import TapeLabel from './TapeLabel.svelte'

let target
let component

/** A `children` snippet: `html` is one element. */
const snippet = (html) => createRawSnippet(() => ({ render: () => html }))

function render(Component, props = {}) {
  component = mount(Component, { target, props })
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

describe('Key', () => {
  const button = () => target.querySelector('button')

  test('a button of class key with its label', () => {
    render(Key, { children: snippet('<span>MUTE</span>') })
    expect(button().classList.contains('key')).toBe(true)
    expect(button().type).toBe('button')
    expect(button().textContent.trim()).toBe('MUTE')
  })

  test('aria-pressed only when pressed is given', () => {
    render(Key, { children: snippet('<span>SHUF</span>') })
    expect(button().hasAttribute('aria-pressed')).toBe(false)
    unmount(component)
    render(Key, { pressed: false })
    expect(button().getAttribute('aria-pressed')).toBe('false')
    unmount(component)
    render(Key, { pressed: true })
    expect(button().getAttribute('aria-pressed')).toBe('true')
  })

  test('no LED unless led is given', () => {
    render(Key, { lit: true })
    expect(button().querySelector('.led')).toBeNull()
  })

  test('its LED takes the led colour, and class on when lit', () => {
    render(Key, { led: 'green', lit: false })
    const led = button().querySelector('.led')
    expect(led.classList.contains('green')).toBe(true)
    expect(led.classList.contains('on')).toBe(false)
    unmount(component)
    render(Key, { led: 'amber', lit: true })
    expect(button().querySelector('.led').classList.contains('on')).toBe(true)
  })

  test('onclick runs on a click', () => {
    const onclick = vi.fn()
    render(Key, { onclick })
    button().click()
    expect(onclick).toHaveBeenCalledOnce()
  })

  test('disabled blocks onclick', () => {
    const onclick = vi.fn()
    render(Key, { onclick, disabled: true })
    expect(button().disabled).toBe(true)
    button().click()
    expect(onclick).not.toHaveBeenCalled()
  })

  test('title, and size sm as a class', () => {
    render(Key, { title: 'Shuffle', size: 'sm' })
    expect(button().title).toBe('Shuffle')
    expect(button().classList.contains('sm')).toBe(true)
  })
})

describe('Led', () => {
  test('a decorative lamp of its colour, on or off', () => {
    render(Led, { color: 'red', on: true })
    const led = target.querySelector('.led')
    expect(led.getAttribute('aria-hidden')).toBe('true')
    expect([...led.classList]).toEqual(expect.arrayContaining(['led', 'red', 'on']))
    unmount(component)
    render(Led, { color: 'red' })
    expect(target.querySelector('.led').classList.contains('on')).toBe(false)
  })
})

describe('Rack', () => {
  test('renders the badge, the label and its children', () => {
    render(Rack, { label: 'Track index', children: snippet('<p>inside</p>') })
    expect(target.querySelector('.badge').textContent).toBe('SH-1400')
    expect(target.querySelector('.label').textContent).toBe('Track index')
    expect(target.querySelector('.rack p').textContent).toBe('inside')
  })

  test('a badge of its own', () => {
    render(Rack, { badge: 'SH-2000', label: 'Display' })
    expect(target.querySelector('.badge').textContent).toBe('SH-2000')
  })

  test('two ears, each with two screw slots', () => {
    render(Rack, { label: 'Display' })
    const ears = [...target.querySelectorAll('.ear')]
    expect(ears).toHaveLength(2)
    for (const ear of ears) {
      expect(ear.getAttribute('aria-hidden')).toBe('true')
      expect(ear.querySelectorAll('.slot')).toHaveLength(2)
    }
  })
})

describe('Panel', () => {
  test('a panel by default, with its children', () => {
    render(Panel, { children: snippet('<p>row</p>') })
    const panel = target.querySelector('.panel')
    expect(panel.classList.contains('well')).toBe(false)
    expect(panel.textContent).toBe('row')
  })

  test('variant well', () => {
    render(Panel, { variant: 'well' })
    expect(target.querySelector('.panel').classList.contains('well')).toBe(true)
  })
})

describe('TapeLabel', () => {
  test('shows its text', () => {
    render(TapeLabel, { text: 'CH 1 · Kitchen · Den' })
    expect(target.querySelector('.tape').textContent).toBe('CH 1 · Kitchen · Den')
  })
})
