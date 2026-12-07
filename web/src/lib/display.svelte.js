/**
 * What the display (Display.svelte) is asked to show besides messages (lib/toast.svelte.js) and
 * the group it follows (lib/focus.js): a screen's context lines, a knob's readout, a one-field
 * form, and its mode while a group is shown. Any screen may set them.
 */
import { toast } from './toast.svelte.js'

/** The display's modes while it shows a group, in DISP order. */
export const MODES = Object.freeze(['now', 'spectrum', 'clock'])
/** Where this device remembers the mode. */
export const MODE_KEY = 'sh1400.displayMode'
/** How long a readout stays after the last showValue. */
export const VALUE_MS = 1500

/**
 * Which layer the display shows, the first of these that is there: a form, a message, a value
 * readout, context lines, the group; else the idle screens.
 * @returns {'form' | 'message' | 'value' | 'context' | 'group' | 'idle'}
 */
export function layer({ form, message, value, context, group }) {
  if (form) return 'form'
  if (message) return 'message'
  if (value) return 'value'
  if (context) return 'context'
  if (group) return 'group'
  return 'idle'
}

/** The remembered mode, or 'now' (none, one it doesn't know, or storage that throws). */
function storedMode() {
  try {
    const mode = localStorage.getItem(MODE_KEY)
    return MODES.includes(mode) ? mode : 'now'
  } catch {
    return 'now'
  }
}

// Raw: each is replaced whole, never changed in place, and a form is known by its identity.
let context = $state.raw(null)
let value = $state.raw(null)
let valueTimer
let form = $state.raw(null)
let mode = $state(storedMode())

export const display = {
  /** Up to three lines a screen gives (Music: source and rooms; Queue: track counts), or null. */
  get context() {
    return context
  },
  /** Set the context lines; null (or none) clears them. A screen clears its own on leaving. */
  setContext(lines) {
    context = lines?.length ? lines : null
  },

  /** The readout shown, {label, value, min, max, text}, or null. */
  get value() {
    return value
  },
  /** Show a readout (a knob turning), until 1.5 s after the last call. */
  showValue(readout) {
    value = readout
    clearTimeout(valueTimer)
    valueTimer = setTimeout(() => (value = null), VALUE_MS)
  },

  /** The open form, or null. */
  get form() {
    return form
  },
  /**
   * Open a one-field form in the display: {title, value, maxLength, kind: 'text' | 'search',
   * onInput(value), onSave(value), onCancel()}. It replaces any form open. Save (Enter, or the
   * SAVE key; ENTER on a search) hands the value to onSave, which closes the form (with the
   * returned close()) once the value is taken: a failed save leaves it open, and its error
   * message (toast.report) shows in the form's title line. Cancel closes it, then calls onCancel.
   * The form keeps `over`, the message showing as it opened: an older one, not the form's.
   * @returns {() => void} close(): closes this form, if it is still the one open.
   */
  openForm({ title, value: initial = '', maxLength, kind = 'text', onInput, onSave, onCancel }) {
    const opened = {
      title,
      value: initial ?? '',
      maxLength,
      kind,
      onInput,
      onSave,
      onCancel,
      over: toast.message,
    }
    form = opened
    return () => {
      if (form === opened) form = null
    }
  },
  /** The form's field changed (Display.svelte). */
  inputForm(text) {
    form?.onInput?.(text)
  },
  /** SAVE (Display.svelte): hand the field's value to onSave. */
  saveForm(text) {
    form?.onSave?.(text)
  },
  /** CANCEL (Display.svelte). */
  cancelForm() {
    const cancelled = form
    form = null
    cancelled?.onCancel?.()
  },

  /** 'now' | 'spectrum' | 'clock': what the display shows of a group. */
  get mode() {
    return mode
  },
  /** DISP: the next mode, remembered on this device. */
  cycle() {
    mode = MODES[(MODES.indexOf(mode) + 1) % MODES.length]
    try {
      localStorage.setItem(MODE_KEY, mode)
    } catch {
      // private mode or storage full: the mode holds until the page reloads
    }
  },

  /** Back to the start: nothing set, mode 'now' (between tests). */
  reset() {
    context = null
    value = null
    clearTimeout(valueTimer)
    form = null
    mode = 'now'
  },
}
