import { flushSync, mount, unmount } from 'svelte'
import { vi } from 'vitest'
import Display from '../src/routes/Display.svelte'
import { fakeLive } from './fake-live.svelte.js'

/**
 * For tests of a page whose one-field forms open in the display (lib/display.svelte.js
 * openForm): the real Display, mounted in a container of its own in the document, with no
 * animation frames and no 2D canvas (jsdom has none). The test undoes the stubs with
 * vi.unstubAllGlobals() and vi.restoreAllMocks(), and calls destroy().
 */
export function mountDisplay() {
  vi.stubGlobal('requestAnimationFrame', () => 1)
  vi.stubGlobal('cancelAnimationFrame', () => {})
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  const target = document.createElement('div')
  document.body.append(target)
  const component = mount(Display, { target, props: { live: fakeLive(null) } })
  flushSync()

  const entry = () => target.querySelector('input.entry')
  return {
    /** The open form's field, or null. */
    entry,
    /** The display's key with the legend `name` (Cancel, Save, Enter, Disp, Tap). */
    key: (name) =>
      [...target.querySelectorAll('button')].find((b) => b.textContent.trim() === name),
    /** Type into the field: `value` as each keystroke would leave it. */
    type(value) {
      entry().value = value
      entry().dispatchEvent(new Event('input', { bubbles: true }))
      flushSync()
    },
    /** Enter in the field. */
    enter() {
      entry().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
      flushSync()
    },
    /** Everything the display holds, as markup (what a secret must never be in). */
    html: () => target.innerHTML,
    destroy() {
      unmount(component)
      target.remove()
    },
  }
}
