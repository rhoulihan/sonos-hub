/**
 * What the display (Display.svelte) is asked to show besides messages (lib/toast.svelte.js) and
 * the group it follows (lib/focus.js): a screen's context lines, a knob's readout, a one-field
 * form, its mode while a group is shown, and this device's contrast boost for cover art. Any
 * screen may set them.
 */
import { errorText } from './format.js'
import { toast } from './toast.svelte.js'

/** The display's modes while it shows a group, in DISP order. */
export const MODES = Object.freeze(['now', 'spectrum', 'clock'])
/** Where this device remembers the mode. */
export const MODE_KEY = 'sh1400.displayMode'
/** Where this device remembers its contrast boost: 'on' or 'off'. */
export const BOOST_KEY = 'sh1400.contrastBoost'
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

/** The remembered contrast boost: on unless this device turned it off (storage that throws: on). */
function storedBoost() {
  try {
    return localStorage.getItem(BOOST_KEY) !== 'off'
  } catch {
    return true
  }
}

// Raw: each is replaced whole, never changed in place, and a form is known by its identity.
let context = $state.raw(null)
let value = $state.raw(null)
let valueTimer
let form = $state.raw(null)
let refusal = $state.raw(null) // {form, text}: why the open form's save was refused
let focusRequest = $state(0)
let busyForm = $state.raw(null) // the form whose save is under way
let mode = $state(storedMode())
let contrastBoost = $state(storedBoost())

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
   * Open a one-field form in the display: {title, value, maxLength, kind: 'text' | 'search' |
   * 'url', onInput(value), onSave(value), onCancel()}. It replaces any form open. A 'url' (a
   * pasted address) and a 'search' are typed without capitals or corrections. Save (Enter, or the
   * SAVE key; ENTER on a search) hands the value to onSave, which closes the form (with the
   * returned close()) once the value is taken; a refused save leaves it open and says why with
   * refuse(). Cancel closes it, then calls onCancel.
   * Messages that show while it is open take its title line (Display.svelte); the form keeps
   * `over`, the message it covered as it opened (toast.cover): an older one, not the form's.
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
      over: toast.cover(),
    }
    form = opened
    refusal = null
    busyForm = null
    return () => {
      if (form === opened) closed()
    }
  },
  /**
   * The open form's save was refused: say why in its title line, and mark its field invalid until
   * it is typed in. `reason` is the failed request (said as toast.report says it), or the text of
   * a reason of the form's own ('Enter a name'). The same reason again is said again.
   */
  refuse(reason) {
    if (typeof reason === 'string') toast.show(reason, 'error', { renew: true })
    else toast.report(reason, { renew: true })
    const text = typeof reason === 'string' ? reason : errorText(reason)
    refusal = form ? { form, text } : null
  },
  /**
   * Away with the error shown (a tap on the dots): the next message shows. If it said why the
   * form's save was refused, the field is no longer marked for it either, so a later error with
   * the same words from elsewhere doesn't mark it.
   */
  dismissError() {
    if (toast.kind !== 'error') return
    if (refusal && toast.text === refusal.text) refusal = null
    toast.dismiss()
  },
  /** Why the open form's save was refused, {form, text}, until its field changes; or null. */
  get refusal() {
    return refusal
  },
  /** The form's field changed (Display.svelte). */
  inputForm(text) {
    refusal = null
    form?.onInput?.(text)
  },
  /** Put focus back in the open form's field (from the page: a question about the save asked
   * there, answered Cancel). Display.svelte does it, for each request. */
  focusForm() {
    if (form) focusRequest += 1
  },
  /** How many times focusForm asked (Display.svelte follows it). */
  get focusRequest() {
    return focusRequest
  },
  /**
   * `target`'s save is under way (`on`), or has settled: while it is, and `target` is the form
   * open, SAVE does nothing and the display shows it busy (Display.svelte). It ends with the
   * form, too: closed, or another opened in its place.
   */
  setBusy(target, on) {
    if (on && target && target === form) busyForm = target
    else if (!on && busyForm === target) busyForm = null
  },
  /** Whether the open form's save is under way. */
  get busy() {
    return form !== null && busyForm === form
  },
  /** SAVE (Display.svelte): hand the field's value to onSave, unless a save is under way. */
  saveForm(text) {
    if (display.busy) return
    form?.onSave?.(text)
  },
  /** CANCEL (Display.svelte). */
  cancelForm() {
    const cancelled = form
    if (cancelled) closed()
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

  /**
   * Whether cover art gets the contrast boost (art.js artLevels: a gamma before dithering, so it
   * stands out more): on unless this device turned it off. Per device, so the TV and a phone may
   * differ.
   */
  get contrastBoost() {
    return contrastBoost
  },
  /** Turn the contrast boost on or off, remembered on this device. */
  setContrastBoost(on) {
    contrastBoost = Boolean(on)
    try {
      localStorage.setItem(BOOST_KEY, contrastBoost ? 'on' : 'off')
    } catch {
      // private mode or storage full: it holds until the page reloads
    }
  },

  /** Back to the start: nothing set, mode 'now', the contrast boost on (between tests). */
  reset() {
    context = null
    value = null
    clearTimeout(valueTimer)
    form = null
    refusal = null
    focusRequest = 0
    busyForm = null
    mode = 'now'
    contrastBoost = true
  },
}

/** No form open: the messages it covered are uncovered. */
function closed() {
  form = null
  refusal = null
  busyForm = null
  toast.uncover()
}
