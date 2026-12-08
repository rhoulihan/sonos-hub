import { createRawSnippet, flushSync, mount, unmount } from 'svelte'
import { createAttachmentKey } from 'svelte/attachments'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { reactive } from '../../test/reactive.svelte.js'
import { prefs } from '../lib/prefs.svelte.js'
import Fader from './Fader.svelte'
import Icon from './Icon.svelte'
import { ADAPTED, DRAWN, ICONS } from './icons.js'
import iconsLicence from '../../public/licenses/lucide-LICENSE.txt?raw'
import Key from './Key.svelte'
import keySource from './Key.svelte?raw'
import Knob from './Knob.svelte'
import Led from './Led.svelte'
import LedLadder from './LedLadder.svelte'
import Panel from './Panel.svelte'
import Rack from './Rack.svelte'
import TapeLabel from './TapeLabel.svelte'
import Toggle from './Toggle.svelte'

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
  prefs.reset()
})

describe('Key', () => {
  const button = () => target.querySelector('button')

  test('a button of class key with its label', () => {
    render(Key, { children: snippet('<span>MUTE</span>') })
    expect(button().classList.contains('key')).toBe(true)
    expect(button().type).toBe('button')
    expect(button().textContent.trim()).toBe('MUTE')
  })

  test('the label sits in an inner legend (it centres; Chrome < 83 cannot flex a button)', () => {
    render(Key, { led: 'amber', children: snippet('<span>MUTE</span>') })
    const legend = button().querySelector('.legend')
    expect(legend.parentElement).toBe(button())
    expect(legend.textContent).toBe('MUTE')
    expect(legend.querySelector('.led')).toBeNull()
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

  test("aria-current only when current is given: a selector key on its own page", () => {
    render(Key, { children: snippet('<span>ROOMS</span>') })
    expect(button().hasAttribute('aria-current')).toBe(false)
    unmount(component)
    render(Key, { current: 'page' })
    expect(button().getAttribute('aria-current')).toBe('page')
  })

  test('label, when given, is its aria-label: a name for a terse legend', () => {
    render(Key, { children: snippet('<span>DISP</span>') })
    expect(button().hasAttribute('aria-label')).toBe(false)
    unmount(component)
    render(Key, { label: 'Display mode', children: snippet('<span>DISP</span>') })
    expect(button().getAttribute('aria-label')).toBe('Display mode')
  })

  test("a button, unless type 'submit' is given: a form's key that sends it", () => {
    render(Key, { type: 'submit', children: snippet('<span>SAVE</span>') })
    expect(button().type).toBe('submit')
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

  test('aria-disabled: still a live button (it keeps focus), but it looks off', () => {
    const onclick = vi.fn()
    render(Key, { onclick, 'aria-disabled': true, children: snippet('<span>SAVE</span>') })
    expect(button().disabled).toBe(false)
    expect(button().getAttribute('aria-disabled')).toBe('true')
    expect(button().classList.contains('off')).toBe(true)
    button().click()
    expect(onclick).toHaveBeenCalledOnce() // its owner decides what a click does meanwhile
  })

  test('aria-disabled false, or none: it looks live', () => {
    render(Key, { 'aria-disabled': false })
    expect(button().getAttribute('aria-disabled')).toBe('false')
    expect(button().classList.contains('off')).toBe(false)
    unmount(component)
    render(Key, {})
    expect(button().hasAttribute('aria-disabled')).toBe(false)
    expect(button().classList.contains('off')).toBe(false)
  })

  test('off looks as disabled does: dim, with no travel when pressed', () => {
    const rule = (selector) => {
      const at = keySource.indexOf(`${selector} {`)
      return at < 0 ? '' : keySource.slice(at, keySource.indexOf('}', at))
    }
    const off = rule('.key.off,\n  .key.off:active')
    expect(off).toMatch(/opacity: 0\.4/)
    expect(off).toMatch(/transform: none/)
    expect(off).toMatch(/box-shadow:/)
  })

  test("a row short of room may close up an md key's letters (--key-spacing); else 0.12em", () => {
    const at = keySource.indexOf('  .key {')
    const rule = keySource.slice(at, keySource.indexOf('}', at))
    expect(rule).toMatch(/letter-spacing: var\(--key-spacing, 0\.12em\);/)
  })

  test('title, and size sm as a class', () => {
    render(Key, { title: 'Shuffle', size: 'sm' })
    expect(button().title).toBe('Shuffle')
    expect(button().classList.contains('sm')).toBe(true)
  })

  test('href: a link that looks the same, its legend and LED inside', () => {
    render(Key, {
      href: '#/pick/LR',
      led: 'amber',
      current: 'page',
      label: 'Music for Living Room',
      children: snippet('<span>MUSIC</span>'),
    })
    const link = target.querySelector('a')
    expect(button()).toBeNull()
    expect(link.classList.contains('key')).toBe(true)
    expect(link.getAttribute('href')).toBe('#/pick/LR')
    expect(link.getAttribute('aria-current')).toBe('page')
    expect(link.getAttribute('aria-label')).toBe('Music for Living Room')
    expect(link.querySelector('.legend').textContent).toBe('MUSIC')
    expect(link.querySelector('.led')).not.toBeNull()
  })

  test('href but disabled: a disabled button (a link cannot be disabled)', () => {
    render(Key, { href: '#/queue/LR', disabled: true, children: snippet('<span>QUEUE</span>') })
    expect(target.querySelector('a')).toBeNull()
    expect(button().disabled).toBe(true)
  })

  test('its text is the legend alone, so a name can be matched exactly', () => {
    render(Key, { led: 'amber', children: snippet('<span>15 min</span>') })
    expect(button().textContent).toBe('15 min')
    unmount(component)
    render(Key, { href: '#/', children: snippet('<span>Back to Rooms</span>') })
    expect(target.querySelector('a').textContent).toBe('Back to Rooms')
  })

  test('other attributes and an {@attach} go to the button', () => {
    const onkeydown = vi.fn()
    let attached = null
    render(Key, {
      'aria-expanded': true,
      onkeydown,
      [createAttachmentKey()]: (node) => {
        attached = node
      },
    })
    expect(button().getAttribute('aria-expanded')).toBe('true')
    button().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(onkeydown).toHaveBeenCalledOnce()
    expect(attached).toBe(button())
  })
})

describe('Icon', () => {
  test('one line drawing a key can show: 24 px, the text colour, decoration only', () => {
    render(Icon, { name: 'mute' })
    const svg = target.querySelector('svg')
    expect(svg.getAttribute('viewBox')).toBe('0 0 24 24')
    expect(svg.getAttribute('width')).toBe('24')
    expect(svg.getAttribute('height')).toBe('24')
    expect(svg.getAttribute('fill')).toBe('none')
    expect(svg.getAttribute('stroke')).toBe('currentColor')
    expect(svg.getAttribute('stroke-width')).toBe('2')
    expect(svg.getAttribute('stroke-linecap')).toBe('round')
    expect(svg.getAttribute('stroke-linejoin')).toBe('round')
    expect(svg.getAttribute('aria-hidden')).toBe('true')
    expect(svg.getAttribute('focusable')).toBe('false')
    expect([...svg.querySelectorAll('path')].map((p) => p.getAttribute('d'))).toEqual(ICONS.mute)
  })

  test('every symbol is path data only, inside the 24 px grid, clear of its edges', () => {
    expect(Object.keys(ICONS).length).toBeGreaterThan(30)
    for (const [name, paths] of Object.entries(ICONS)) {
      expect(paths.length, name).toBeGreaterThan(0)
      for (const d of paths) {
        expect(d, name).toMatch(/^M[\d.\s-]/)
        expect(d, name).toMatch(/^[MmLlHhVvCcSsAaZz\d.,\s-]+$/)
      }
    }
  })

  test('each point a symbol moves or draws to is inside 2–22: its 2 px stroke stays in the frame', () => {
    // jsdom has no SVG geometry: the absolute M and L points stand in for a symbol's bounds.
    for (const [name, paths] of Object.entries(ICONS)) {
      for (const d of paths) {
        for (const [, x, y] of d.matchAll(/[ML](-?[\d.]+)[\s,]+(-?[\d.]+)/g)) {
          for (const v of [Number(x), Number(y)]) {
            expect(v, `${name}: ${d}`).toBeGreaterThanOrEqual(2)
            expect(v, `${name}: ${d}`).toBeLessThanOrEqual(22)
          }
        }
      }
    }
  })

  test('each symbol says where it comes from: adapted from Lucide or Feather, or drawn here', () => {
    for (const name of Object.keys(ICONS)) {
      expect(name in ADAPTED !== DRAWN.includes(name), name).toBe(true) // one or the other
    }
    expect(Object.keys(ADAPTED).filter((name) => !(name in ICONS))).toEqual([])
    expect(DRAWN.filter((name) => !(name in ICONS))).toEqual([])
    for (const source of Object.values(ADAPTED)) expect(source).toMatch(/^[a-z0-9-]+$/)
  })

  test("Lucide's licence beside them, its Feather notice included", () => {
    expect(iconsLicence).toMatch(
      /^ISC License\n\nCopyright \(c\) \d{4} Lucide Icons and Contributors/,
    )
    expect(iconsLicence).toContain('The following Lucide icons are derived from the Feather project')
    expect(iconsLicence).toContain('Copyright (c) 2013-present Cole Bemis')
  })

  test("'busy' turns, as the spinners do: a request under way (LOAD MORE, CONNECT)", () => {
    render(Icon, { name: 'busy' })
    expect(target.querySelector('svg').classList.contains('spin')).toBe(true)
    unmount(component)
    render(Icon, { name: 'more' })
    expect(target.querySelector('svg').classList.contains('spin')).toBe(false)
  })

  test('a name it does not know draws nothing', () => {
    render(Icon, { name: 'no-such-symbol' })
    expect(target.querySelectorAll('path')).toHaveLength(0)
  })
})

describe('Key: ICON KEYS', () => {
  const button = () => target.querySelector('button')
  const legend = () => button().querySelector('.legend')
  /** Its accessible name: its aria-label, else its text, leaving out what is hidden from all
   * (the hidden attribute) or from screen readers (aria-hidden). */
  const named = (key) => {
    if (key.hasAttribute('aria-label')) return key.getAttribute('aria-label')
    const spoken = key.cloneNode(true)
    for (const gone of spoken.querySelectorAll('[hidden], [aria-hidden="true"]')) gone.remove()
    return spoken.textContent
  }

  test('off (the default): the words, as ever, even with an icon given', () => {
    render(Key, { icon: 'mute', led: 'red', children: snippet('<span>Mute</span>') })
    expect(legend().textContent).toBe('Mute')
    expect(button().querySelector('svg')).toBeNull()
    expect(button().hasAttribute('aria-label')).toBe(false)
    expect(button().hasAttribute('title')).toBe(false)
    expect(button().textContent).toBe('Mute')
  })

  test('on: the symbol in place of the words; its name and hover text stay the words', () => {
    prefs.setIconKeys(true)
    render(Key, { icon: 'mute', led: 'red', children: snippet('<span>Mute</span>') })
    const svg = legend().querySelector('svg')
    expect(svg).not.toBeNull()
    expect([...svg.querySelectorAll('path')].map((p) => p.getAttribute('d'))).toEqual(ICONS.mute)
    expect(legend().textContent).toBe('') // nothing to read on the key's face
    expect(named(button())).toBe('Mute')
    expect(button().title).toBe('Mute')
    // The words stay in the key, unseen but read out (visually hidden): they name it.
    const words = button().querySelector('.words')
    expect(words.textContent).toBe('Mute')
    expect(words.hasAttribute('hidden')).toBe(false)
    expect(button().hasAttribute('aria-label')).toBe(false)
    expect(words.contains(svg)).toBe(false)
    const at = keySource.indexOf('  .words {')
    expect(keySource.slice(at, keySource.indexOf('}', at))).toMatch(/clip: rect\(0 0 0 0\);/)
    expect(button().querySelector('.led')).not.toBeNull() // the LED as before
  })

  test('on: its name is there from the first render, before any effect has run', () => {
    prefs.setIconKeys(true)
    const props = { icon: 'mute', children: snippet('<span>Mute</span>') }
    component = mount(Key, { target, props })
    // No flushSync: what the render alone gives.
    expect(named(button())).toBe('Mute')
  })

  test('on: a label given is the name and the hover text; a title given stays the title', () => {
    prefs.setIconKeys(true)
    render(Key, {
      icon: 'shuffle',
      label: 'Shuffle',
      children: snippet('<span>Shuf</span>'),
    })
    expect(named(button())).toBe('Shuffle')
    expect(button().title).toBe('Shuffle')
    unmount(component)
    render(Key, {
      icon: 'display',
      label: 'Display mode',
      title: 'Display: Clock',
      children: snippet('<span>Disp</span>'),
    })
    expect(named(button())).toBe('Display mode')
    expect(button().title).toBe('Display: Clock')
  })

  test('on, but no icon given: the words (a key whose legend is data: a room, a day)', () => {
    prefs.setIconKeys(true)
    render(Key, { children: snippet('<span>Patio</span>') })
    expect(legend().textContent).toBe('Patio')
    expect(button().querySelector('svg')).toBeNull()
    expect(button().hasAttribute('aria-label')).toBe(false)
  })

  test('a link too', () => {
    prefs.setIconKeys(true)
    render(Key, { href: '#/queue/LR', icon: 'queue', children: snippet('<span>Queue</span>') })
    const link = target.querySelector('a')
    expect(link.querySelector('.legend svg')).not.toBeNull()
    expect(named(link)).toBe('Queue')
    expect(link.title).toBe('Queue')
  })

  test('the switch flipped: every key follows at once, no reload', () => {
    render(Key, { icon: 'mute', children: snippet('<span>Mute</span>') })
    expect(button().querySelector('svg')).toBeNull()
    prefs.setIconKeys(true)
    flushSync()
    expect(legend().querySelector('svg')).not.toBeNull()
    expect(named(button())).toBe('Mute')
    prefs.setIconKeys(false)
    flushSync()
    expect(button().querySelector('svg')).toBeNull()
    expect(legend().textContent).toBe('Mute')
    expect(button().hasAttribute('aria-label')).toBe(false)
    expect(button().hasAttribute('title')).toBe(false)
  })

  test('words that change (RECONNECT for CONNECT): its name follows, and its hover text', async () => {
    prefs.setIconKeys(true)
    render(Key, { icon: 'connect', children: snippet('<span>Connect</span>') })
    expect(named(button())).toBe('Connect')
    button().querySelector('.words span').firstChild.nodeValue = 'Reconnect' // as Svelte does
    expect(named(button())).toBe('Reconnect') // at once: the words name the key
    await Promise.resolve() // the mutation is noticed
    flushSync()
    expect(button().title).toBe('Reconnect')
  })

  test('the icon changes with its prop (RPT 1 for RPT)', () => {
    prefs.setIconKeys(true)
    const props = reactive({ icon: 'repeat', children: snippet('<span>Rpt</span>') })
    render(Key, props)
    props.icon = 'repeat-one'
    flushSync()
    const ds = [...legend().querySelectorAll('path')].map((p) => p.getAttribute('d'))
    expect(ds).toEqual(ICONS['repeat-one'])
  })

  test('every symbol is centred, LED or none, so a row lines up; an LED goes up into its corner', () => {
    prefs.setIconKeys(true)
    render(Key, { icon: 'music', led: 'amber', children: snippet('<span>Music</span>') })
    expect(legend().classList.contains('low')).toBe(false)
    expect(button().querySelector('.lamp').classList.contains('corner')).toBe(true)
    unmount(component)
    prefs.setIconKeys(false)
    render(Key, { icon: 'music', led: 'amber', children: snippet('<span>Music</span>') })
    expect(button().querySelector('.lamp').classList.contains('corner')).toBe(false) // words
    const rule = (selector) => {
      const at = keySource.indexOf(`  ${selector} {`)
      return at < 0 ? '' : keySource.slice(at, keySource.indexOf('}', at))
    }
    expect(rule('.legend.low')).toBe('') // no symbol sits low
    // 3 to 9 px down: 2 px above a symbol drawn from 11 px down in a 44 px key.
    expect(rule('.lamp.corner')).toMatch(/top: 3px;/)
    expect(rule('.lamp.corner')).toMatch(/right: 4px;/)
  })

  test('room for the symbol in a 44 px key: an icon key is padded less', () => {
    const at = keySource.indexOf('  .key.icon {')
    expect(at).toBeGreaterThan(0)
    const rule = keySource.slice(at, keySource.indexOf('}', at))
    expect(rule).toMatch(/padding: 0 10px;/) // 24 + 2 × 10 = 44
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
  test('renders the label and its children; no badge unless given (one on the screen)', () => {
    render(Rack, { label: 'Track index', children: snippet('<p>inside</p>') })
    expect(target.querySelector('.badge')).toBeNull()
    expect(target.querySelector('.label').textContent).toBe('Track index')
    expect(target.querySelector('.rack p').textContent).toBe('inside')
  })

  test('a badge when given: the display\'s rack, SH-1400', () => {
    render(Rack, { badge: 'SH-1400', label: 'Display' })
    expect(target.querySelector('.badge').textContent).toBe('SH-1400')
    expect(target.querySelector('.label').textContent).toBe('Display')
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
    expect(target.querySelector('.tape').classList.contains('wrap')).toBe(false)
  })

  test('wrap: a long name goes on to a second line rather than being cut', () => {
    render(TapeLabel, { text: 'CH 1 · Living Room · Den · Kitchen · Patio', wrap: true })
    expect(target.querySelector('.tape').classList.contains('wrap')).toBe(true)
  })
})

describe('Fader', () => {
  const range = () => target.querySelector('input')

  /** Sets the range to `v` and fires the events a drag or a key press would. */
  function slide(v, ...types) {
    range().value = String(v)
    for (const type of types) range().dispatchEvent(new Event(type, { bubbles: true }))
  }

  test('a native range with the given aria-label, 0 to 100 in steps of 1 by default', () => {
    render(Fader, { value: 40, label: 'Volume' })
    expect(range().matches('input[type=range]')).toBe(true)
    expect(range().getAttribute('aria-label')).toBe('Volume')
    expect([range().min, range().max, range().step, range().value]).toEqual(['0', '100', '1', '40'])
    expect(range().classList.contains('fader')).toBe(true)
  })

  test('min, max, step and a value below 0', () => {
    render(Fader, { value: -6, min: -10, max: 10, step: 2, label: 'Level' })
    const attrs = [range().min, range().max, range().step, range().value]
    expect(attrs).toEqual(['-10', '10', '2', '-6'])
  })

  test('oninput gets each value as a number', () => {
    const oninput = vi.fn()
    render(Fader, { value: 40, label: 'Volume', oninput })
    slide(41, 'input')
    slide(45, 'input')
    expect(oninput.mock.calls).toEqual([[41], [45]])
  })

  test('onchange once when a drag ends, whichever end event comes first', () => {
    const onchange = vi.fn()
    render(Fader, { value: 40, label: 'Volume', onchange })
    slide(50, 'input', 'change', 'pointerup')
    expect(onchange.mock.calls).toEqual([[50]])
    slide(60, 'input', 'pointerup', 'change')
    expect(onchange.mock.calls).toEqual([[50], [60]])
  })

  test('onchange even when a drag ends where it began (no native change)', () => {
    const onchange = vi.fn()
    render(Fader, { value: 40, label: 'Volume', onchange })
    slide(45, 'input')
    slide(40, 'input', 'pointerup')
    expect(onchange.mock.calls).toEqual([[40]])
  })

  test('no onchange for a touch that moved nothing', () => {
    const onchange = vi.fn()
    render(Fader, { value: 40, label: 'Volume', onchange })
    slide(40, 'pointerup', 'blur')
    expect(onchange).not.toHaveBeenCalled()
  })

  test('disabled', () => {
    render(Fader, { value: 40, label: 'Volume', disabled: true })
    expect(range().disabled).toBe(true)
  })

  /**
   * A press going down at `clientX` on the fader, laid out 300 px wide from x 0: its 22 px cap's
   * centre is at 11 + value / 100 × 278 (at 40: 122).
   */
  function press(clientX, pointerType = 'touch', type = 'pointerdown') {
    range().getBoundingClientRect = () => ({ left: 0, top: 0, width: 300, height: 44 })
    range().dispatchEvent(new PointerEvent(type, { clientX, pointerType, bubbles: true }))
  }

  describe('on a touch screen, only the cap moves it', () => {
    test('a touch off the cap moves nothing: the slot jumps no value, and none is sent', () => {
      const oninput = vi.fn()
      const onchange = vi.fn()
      render(Fader, { value: 40, label: 'Volume', oninput, onchange })
      press(280) // near the slot's right end
      slide(93, 'input') // the browser jumps the cap under the finger
      expect(range().value).toBe('40') // put back
      slide(95, 'input') // the finger slides along the slot
      expect(range().value).toBe('40')
      slide(95, 'pointerup', 'change')
      expect(oninput).not.toHaveBeenCalled()
      expect(onchange).not.toHaveBeenCalled()
    })

    test('a touch on the cap drags it, a finger either side of its centre counting', () => {
      const oninput = vi.fn()
      const onchange = vi.fn()
      render(Fader, { value: 40, label: 'Volume', oninput, onchange })
      press(122 + 21) // 21 px right of the centre: still the cap, for a finger
      slide(47, 'input')
      slide(52, 'input', 'pointerup')
      expect(oninput.mock.calls).toEqual([[47], [52]])
      expect(onchange.mock.calls).toEqual([[52]])
      press(122 - 24) // past the reach, left (the value given is still 40)
      slide(30, 'input')
      expect(oninput).toHaveBeenCalledTimes(2)
    })

    test('each touch is judged afresh: after one off the cap ends (or is cancelled), the cap drags', () => {
      const oninput = vi.fn()
      render(Fader, { value: 40, label: 'Volume', oninput })
      press(280)
      slide(93, 'input')
      press(280, 'touch', 'pointercancel') // a swipe that became a scroll
      press(122)
      slide(45, 'input')
      expect(oninput.mock.calls).toEqual([[45]])
    })

    test('the keyboard after a touch off the cap still moves it', () => {
      const oninput = vi.fn()
      render(Fader, { value: 40, label: 'Volume', oninput })
      press(280)
      slide(93, 'input', 'pointerup')
      slide(41, 'input') // an arrow key
      expect(oninput.mock.calls).toEqual([[41]])
    })

    test('a mouse or a pen may still click anywhere on the slot', () => {
      const oninput = vi.fn()
      render(Fader, { value: 40, label: 'Volume', oninput })
      press(280, 'mouse')
      slide(93, 'input', 'pointerup')
      press(20, 'pen')
      slide(3, 'input', 'pointerup')
      expect(oninput.mock.calls).toEqual([[93], [3]])
    })

    test('the cap is found by its own range: min, max and a value below 0', () => {
      const oninput = vi.fn()
      render(Fader, { value: -5, min: -10, max: 10, label: 'Level', oninput })
      press(11 + 0.25 * 278) // -5 is a quarter of the way along
      slide(-4, 'input')
      expect(oninput.mock.calls).toEqual([[-4]])
    })
  })
})

describe('Knob', () => {
  const knob = () => target.querySelector('[role=slider]')
  const now = () => knob().getAttribute('aria-valuenow')
  const key = (k, type = 'keydown', init = {}) =>
    knob().dispatchEvent(
      new KeyboardEvent(type, { key: k, bubbles: true, cancelable: true, ...init }),
    )
  const pointer = (type, clientY, pointerId = 1) =>
    knob().dispatchEvent(new PointerEvent(type, { clientY, pointerId, bubbles: true }))

  const bass = (props = {}) =>
    render(Knob, { value: 3, min: -10, max: 10, label: 'Bass', ...props })

  test('a focusable slider with its range, value and label', () => {
    bass()
    expect(knob().getAttribute('tabindex')).toBe('0')
    expect(knob().getAttribute('aria-label')).toBe('Bass')
    expect(knob().getAttribute('aria-valuemin')).toBe('-10')
    expect(knob().getAttribute('aria-valuemax')).toBe('10')
    expect(now()).toBe('3')
    expect(knob().getAttribute('aria-valuetext')).toBe('3')
    expect(knob().hasAttribute('aria-disabled')).toBe(false)
    expect(knob().getAttribute('aria-orientation')).toBe('vertical')
  })

  test('aria-valuetext and the readout use format', () => {
    const format = (v) => (v === 0 ? 'C' : v < 0 ? `L ${-v}` : `R ${v}`)
    render(Knob, { value: -40, min: -100, max: 100, label: 'Balance', format })
    expect(knob().getAttribute('aria-valuetext')).toBe('L 40')
    expect(target.querySelector('.readout').textContent).toBe('L 40')
    key('End')
    flushSync()
    expect(knob().getAttribute('aria-valuetext')).toBe('R 100')
  })

  test('valuetext, when given, is what aria-valuetext says; the readout stays format', () => {
    const format = (v) => (v === 0 ? 'C' : v < 0 ? `L ${-v}` : `R ${v}`)
    const valuetext = (v) =>
      v === 0 ? 'centre' : v < 0 ? `${-v} to the left` : `${v} to the right`
    render(Knob, { value: -40, min: -100, max: 100, label: 'Balance', format, valuetext })
    expect(knob().getAttribute('aria-valuetext')).toBe('40 to the left')
    expect(target.querySelector('.readout').textContent).toBe('L 40')
  })

  test('ArrowUp from 3 gives 4, and says so through oninput', () => {
    const oninput = vi.fn()
    bass({ oninput })
    key('ArrowUp')
    flushSync()
    expect(now()).toBe('4')
    expect(oninput.mock.calls).toEqual([[4]])
  })

  test('End gives max, Home gives min', () => {
    bass()
    key('End')
    flushSync()
    expect(now()).toBe('10')
    key('Home')
    flushSync()
    expect(now()).toBe('-10')
  })

  test('clamped at the ends: no oninput when nothing moves', () => {
    const oninput = vi.fn()
    bass({ value: 10, oninput })
    key('ArrowUp')
    key('PageUp')
    flushSync()
    expect(now()).toBe('10')
    expect(oninput).not.toHaveBeenCalled()
  })

  test('its keys do not scroll the page; others pass through', () => {
    bass()
    expect(key('ArrowDown')).toBe(false)
    expect(key('Tab')).toBe(true)
  })

  test('onchange on keyup after a change, not before and not without one', () => {
    const onchange = vi.fn()
    bass({ onchange })
    key('ArrowUp')
    key('ArrowUp')
    expect(onchange).not.toHaveBeenCalled()
    key('ArrowUp', 'keyup')
    expect(onchange.mock.calls).toEqual([[5]])
    key('Tab', 'keyup')
    key('ArrowUp', 'keyup')
    expect(onchange).toHaveBeenCalledOnce()
  })

  test('a vertical drag turns it (160 px for the full range: 8 px a step here)', () => {
    const oninput = vi.fn()
    const onchange = vi.fn()
    bass({ value: 0, oninput, onchange })
    pointer('pointerdown', 100)
    pointer('pointermove', 60)
    flushSync()
    expect(now()).toBe('5')
    pointer('pointermove', 116)
    flushSync()
    expect(now()).toBe('-2')
    expect(oninput.mock.calls).toEqual([[5], [-2]])
    expect(onchange).not.toHaveBeenCalled()
    pointer('pointerup', 116)
    expect(onchange.mock.calls).toEqual([[-2]])
    pointer('pointermove', 0)
    flushSync()
    expect(now()).toBe('-2')
  })

  test('80 px up from the middle reaches the top, whatever the range', () => {
    render(Knob, { value: 0, min: -100, max: 100, label: 'Balance' })
    pointer('pointerdown', 100)
    pointer('pointermove', 20)
    flushSync()
    expect(now()).toBe('100')
    unmount(component)
    bass({ value: 0 })
    pointer('pointerdown', 100)
    pointer('pointermove', 20)
    flushSync()
    expect(now()).toBe('10')
  })

  test('sweepPx sets the drag for the full range', () => {
    bass({ value: 0, sweepPx: 40 })
    pointer('pointerdown', 100)
    pointer('pointermove', 90)
    flushSync()
    expect(now()).toBe('5')
  })

  test('a second pointer does not take over a drag', () => {
    bass({ value: 0 })
    pointer('pointerdown', 100, 1)
    pointer('pointerdown', 50, 2)
    pointer('pointermove', 60, 1)
    pointer('pointermove', 0, 2)
    flushSync()
    expect(now()).toBe('5')
  })

  test('a lost pointer capture ends the drag', () => {
    const onchange = vi.fn()
    bass({ value: 0, onchange })
    pointer('pointerdown', 100)
    pointer('pointermove', 92)
    pointer('lostpointercapture', 92)
    expect(onchange.mock.calls).toEqual([[1]])
    pointer('pointermove', 20)
    pointer('pointerup', 20)
    flushSync()
    expect(now()).toBe('1')
    expect(onchange).toHaveBeenCalledOnce()
  })

  test('leaving the knob mid-turn ends the turn', () => {
    const onchange = vi.fn()
    bass({ onchange })
    key('ArrowUp')
    knob().dispatchEvent(new FocusEvent('blur'))
    expect(onchange.mock.calls).toEqual([[4]])
    knob().dispatchEvent(new FocusEvent('blur'))
    expect(onchange).toHaveBeenCalledOnce()
  })

  test('with Alt, Ctrl or Meta held its keys are the browser\'s', () => {
    const oninput = vi.fn()
    bass({ oninput })
    for (const held of ['altKey', 'ctrlKey', 'metaKey']) {
      expect(key('ArrowUp', 'keydown', { [held]: true }), held).toBe(true)
    }
    flushSync()
    expect(now()).toBe('3')
    expect(oninput).not.toHaveBeenCalled()
  })

  test('only the main mouse button drags', () => {
    bass({ value: 0 })
    knob().dispatchEvent(
      new PointerEvent('pointerdown', { clientY: 100, pointerId: 1, button: 2, bubbles: true }),
    )
    pointer('pointermove', 40)
    flushSync()
    expect(now()).toBe('0')
  })

  test('a cancelled drag ends it too', () => {
    const onchange = vi.fn()
    bass({ value: 0, onchange })
    pointer('pointerdown', 100)
    pointer('pointermove', 94)
    pointer('pointercancel', 94)
    expect(onchange.mock.calls).toEqual([[1]])
  })

  test('disabled: out of the tab order, keys and drags do nothing', () => {
    const oninput = vi.fn()
    bass({ disabled: true, oninput })
    expect(knob().getAttribute('tabindex')).toBe('-1')
    expect(knob().getAttribute('aria-disabled')).toBe('true')
    key('ArrowUp')
    pointer('pointerdown', 100)
    pointer('pointermove', 40)
    flushSync()
    expect(now()).toBe('3')
    expect(oninput).not.toHaveBeenCalled()
  })

  test('the pointer turns from -135 to +135 degrees', () => {
    const turn = () => target.querySelector('.pointer').getAttribute('transform')
    bass({ value: -10 })
    expect(turn()).toBe('rotate(-135 32 32)')
    key('End')
    flushSync()
    expect(turn()).toBe('rotate(135 32 32)')
    key('Home')
    for (let i = 0; i < 5; i++) key('PageUp')
    flushSync()
    expect(now()).toBe('0')
    expect(turn()).toBe('rotate(0 32 32)')
  })

  test('eleven ticks, three of them major; the cap takes its colour', () => {
    bass({ cap: 'blue' })
    expect(target.querySelectorAll('.tick')).toHaveLength(11)
    expect(target.querySelectorAll('.tick.major')).toHaveLength(3)
    expect(target.querySelector('.cap').classList.contains('blue')).toBe(true)
    expect(target.querySelector('svg').getAttribute('aria-hidden')).toBe('true')
  })

  test('its label is printed under it', () => {
    bass()
    expect(target.querySelector('.name').textContent).toBe('Bass')
  })
})

describe('Toggle', () => {
  const button = () => target.querySelector('button')
  const lever = () => target.querySelector('.lever')

  test('a switch with its label below', () => {
    render(Toggle, { label: 'Loudness' })
    expect(button().getAttribute('role')).toBe('switch')
    expect(button().type).toBe('button')
    expect(button().getAttribute('aria-checked')).toBe('false')
    expect(target.querySelector('.name').textContent).toBe('Loudness')
    expect(target.querySelector('svg').getAttribute('aria-hidden')).toBe('true')
  })

  test('a click flips aria-checked and calls onchange(true), then onchange(false)', () => {
    const onchange = vi.fn()
    render(Toggle, { checked: false, label: 'Loudness', onchange })
    button().click()
    flushSync()
    expect(button().getAttribute('aria-checked')).toBe('true')
    expect(onchange.mock.calls).toEqual([[true]])
    button().click()
    flushSync()
    expect(button().getAttribute('aria-checked')).toBe('false')
    expect(onchange.mock.calls).toEqual([[true], [false]])
  })

  test('the lever is up and ON lit when on, down and dark when off', () => {
    render(Toggle, { checked: true, label: 'Light' })
    expect(lever().getAttribute('y2')).toBe('14')
    expect(target.querySelector('.word').classList.contains('lit')).toBe(true)
    unmount(component)
    render(Toggle, { checked: false, label: 'Light' })
    expect(lever().getAttribute('y2')).toBe('54')
    expect(target.querySelector('.word').classList.contains('lit')).toBe(false)
  })

  test('a flip holds while checked is unchanged; a caller owning the state can undo it', () => {
    const onchange = (v) => (props.checked = v) // the caller's own state
    const props = reactive({ checked: false, label: 'Loudness', onchange })
    render(Toggle, props)
    button().click()
    flushSync()
    expect(button().getAttribute('aria-checked')).toBe('true')
    props.checked = false // the request failed
    flushSync()
    expect(button().getAttribute('aria-checked')).toBe('false')
  })

  test('any other attribute goes to the button: a fuller name, a description', () => {
    render(Toggle, {
      label: 'Lock',
      'aria-label': 'Lock touch controls',
      'aria-describedby': 'lock-note',
    })
    expect(button().getAttribute('aria-label')).toBe('Lock touch controls')
    expect(button().getAttribute('aria-describedby')).toBe('lock-note')
    expect(target.querySelector('.name').textContent).toBe('Lock')
  })

  test('disabled blocks the flip', () => {
    const onchange = vi.fn()
    render(Toggle, { checked: false, label: 'Lock', onchange, disabled: true })
    expect(button().disabled).toBe(true)
    button().click()
    flushSync()
    expect(button().getAttribute('aria-checked')).toBe('false')
    expect(onchange).not.toHaveBeenCalled()
  })
})

describe('LedLadder', () => {
  const segs = () => [...target.querySelectorAll('.seg')]
  const lit = () => target.querySelectorAll('.seg.on').length

  test('decorative, twelve segments', () => {
    render(LedLadder, { value: 50 })
    expect(target.querySelector('.ladder').getAttribute('aria-hidden')).toBe('true')
    expect(segs()).toHaveLength(12)
  })

  test.each([
    [0, 0],
    [50, 6],
    [100, 12],
  ])('at %i lights %i segments', (value, count) => {
    render(LedLadder, { value })
    expect(lit()).toBe(count)
  })

  test('lit from the bottom: rounds to the nearest segment', () => {
    render(LedLadder, { value: 30 })
    expect(segs().map((s) => s.classList.contains('on'))).toEqual([
      ...Array(4).fill(true),
      ...Array(8).fill(false),
    ])
  })

  test('green for 1-8, amber for 9-10, red for 11-12', () => {
    render(LedLadder, { value: 0 })
    const colour = (s) => ['green', 'amber', 'red'].filter((c) => s.classList.contains(c))
    expect(segs().map(colour)).toEqual([
      ...Array(8).fill(['green']),
      ...Array(2).fill(['amber']),
      ...Array(2).fill(['red']),
    ])
  })

  test('segments, and values out of range light none or all', () => {
    render(LedLadder, { value: 150, segments: 20 })
    expect(segs()).toHaveLength(20)
    expect(lit()).toBe(20)
    unmount(component)
    render(LedLadder, { value: -5 })
    expect(lit()).toBe(0)
    unmount(component)
    render(LedLadder, { value: null })
    expect(lit()).toBe(0)
  })
})
