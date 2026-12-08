import { createRawSnippet, flushSync, mount, unmount } from 'svelte'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { home } from '../../test/home.js'
import Confirm from './Confirm.svelte'
import GroupGate from './GroupGate.svelte'
import LoadError from './LoadError.svelte'

// The small parts the screens share, built from the kit: Confirm, LoadError and GroupGate.

let target
let component

function render(Component, props) {
  component = mount(Component, { target, props })
  flushSync()
}

const button = (text) =>
  [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === text)
const led = (element) => element.querySelector('.led')

beforeEach(() => {
  target = document.createElement('div')
  document.body.append(target)
})

afterEach(() => {
  unmount(component)
  target.remove()
})

describe('Confirm', () => {
  const props = (extra) => ({
    label: 'Delete',
    name: 'Delete Example FM',
    question: 'Delete Example FM?',
    action: 'Delete',
    onconfirm: vi.fn(),
    ...extra,
  })

  test('a key with a red LED, named by `name`', () => {
    render(Confirm, props())
    const opener = target.querySelector('button')
    expect(opener.classList.contains('key')).toBe(true)
    expect(opener.getAttribute('aria-label')).toBe('Delete Example FM')
    expect(led(opener).classList.contains('red')).toBe(true)
    expect(led(opener).classList.contains('on')).toBe(false)
  })

  test('tapped, it asks on a panel: Cancel takes focus; the action key has its red LED lit', () => {
    render(Confirm, props())
    button('Delete').click()
    flushSync()
    const ask = target.querySelector('.ask')
    expect(ask.getAttribute('role')).toBe('group')
    expect(ask.getAttribute('aria-label')).toBe('Delete Example FM?')
    expect(ask.querySelector('.panel')).not.toBeNull()
    expect(ask.textContent).toContain('Delete Example FM?')
    expect(document.activeElement).toBe(button('Cancel'))
    expect(button('Cancel').classList.contains('key')).toBe(true)
    expect(led(button('Delete')).classList.contains('on')).toBe(true)
  })

  test('Cancel, or Escape, goes back to the key and puts focus on it', () => {
    render(Confirm, props())
    button('Delete').click()
    flushSync()
    button('Cancel').click()
    flushSync()
    expect(target.querySelector('.ask')).toBeNull()
    expect(document.activeElement).toBe(target.querySelector('button'))

    button('Delete').click()
    flushSync()
    const outside = vi.fn()
    document.body.addEventListener('keydown', outside)
    button('Cancel').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    document.body.removeEventListener('keydown', outside)
    flushSync()
    expect(target.querySelector('.ask')).toBeNull()
    expect(document.activeElement).toBe(target.querySelector('button'))
    expect(outside).not.toHaveBeenCalled() // a panel around it that closes on Escape stays open
  })

  test('the action confirms; focus() puts focus back on the key', () => {
    const onconfirm = vi.fn()
    render(Confirm, props({ onconfirm }))
    button('Delete').click()
    flushSync()
    button('Delete').click()
    flushSync()
    expect(onconfirm).toHaveBeenCalledOnce()
    document.body.focus()
    component.focus()
    expect(document.activeElement).toBe(target.querySelector('button'))
  })
})

describe('LoadError', () => {
  test('why, on a panel, and a Try again key', () => {
    const onretry = vi.fn()
    render(LoadError, { text: "Patio isn't responding", onretry })
    expect(target.querySelector('.panel').textContent.replace(/\s+/g, ' ').trim()).toBe(
      "Patio isn't responding. Try again",
    )
    expect(button('Try again').classList.contains('key')).toBe(true)
    button('Try again').click()
    expect(onretry).toHaveBeenCalledOnce()
  })
})

describe('GroupGate', () => {
  const children = createRawSnippet((card) => ({ render: () => `<p>${card().key}</p>` }))

  test('a group that is gone: why, on a panel, and a key back to Rooms', () => {
    render(GroupGate, { state: home(), coord: 'GONE', children })
    const panel = target.querySelector('.panel')
    expect(panel.textContent).toContain('This group is gone')
    const back = panel.querySelector('a')
    expect(back.classList.contains('key')).toBe(true)
    expect(back.getAttribute('href')).toBe('#/')
    expect(back.textContent).toBe('Back to Rooms')
  })

  test("the group's page once the state has it", () => {
    render(GroupGate, { state: home(), coord: 'PAT', children })
    expect(target.textContent).toBe('PAT')
  })
})
