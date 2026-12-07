/**
 * The app's messages, shown one at a time on the display (Display.svelte, in App.svelte) and read
 * out by its live region. Any page may send one, also from a request that ends after the page has
 * gone: "Patio isn't responding" is still news. `toast.report` and `toast.show` can be passed
 * around as callbacks.
 *
 * They queue in order, at most 5 waiting (a sixth drops the oldest waiting); one the same as the
 * message shown or the last one waiting is dropped. Two exceptions show the same message anew (a
 * new message, holding its time again): one said again on purpose (`renew`, a form's save refused
 * again), and one covered by a form (`cover`) said again, which is news for that form.
 * - A notice holds max(4 s, 3 s for each 60 characters begun), then the next one shows.
 * - An error holds until dismissed (a tap on the display, or DISP), or for the same time when
 *   others are waiting; one that has held its time gives way at once to a newer message.
 */
import { ApiError } from './api.js'
import { errorText } from './format.js'

const MAX_WAITING = 5

/** How long a message holds: max(4000, ceil(length / 60) × 3000) ms (a display page is 3 s). */
export const holdMs = (text) => Math.max(4000, Math.ceil(text.length / 60) * 3000)

let current = $state.raw(null) // {text, kind, at}: the message shown, or null
let waiting = []
let timer
let held = false // the current message has held its time
let covered = null // the message shown as a form opened over it

function next() {
  clearTimeout(timer)
  held = false
  const message = waiting.shift()
  current = message ? { ...message, at: Date.now() } : null
  if (current) timer = setTimeout(heldItsTime, holdMs(current.text))
}

function heldItsTime() {
  held = true
  if (current.kind !== 'error' || waiting.length) next()
}

const same = (a, text, kind) => a?.text === text && a.kind === kind

/** The message shown, shown anew: a new message, holding its time again. */
function renewed() {
  clearTimeout(timer)
  held = false
  current = { ...current, at: Date.now() }
  timer = setTimeout(heldItsTime, holdMs(current.text))
}

/**
 * Queue `text` as a message; `kind` 'notice' (the default) or 'error'. The same message as the
 * one shown, or as the last one waiting, is dropped: a repeated failure is said once. But the
 * same as the one shown shows anew when it is said again on purpose (`renew`) or a form covers
 * it (cover).
 */
function show(text, kind = 'notice', { renew = false } = {}) {
  if (same(current, text, kind)) {
    if (renew || current === covered) renewed()
    return
  }
  if (same(waiting[waiting.length - 1], text, kind)) return
  waiting.push({ text, kind })
  if (waiting.length > MAX_WAITING) waiting.shift()
  if (!current || held) next()
}

/**
 * A failed request, said briefly; anything that isn't the hub saying no is logged as a bug.
 * `renew` as for show.
 */
function report(error, { renew = false } = {}) {
  if (!(error instanceof ApiError)) console.error(error)
  show(errorText(error), 'error', { renew })
}

/**
 * A form opens over the messages (display.openForm): an error that has held its time goes, and
 * the message still shown is covered, so the same said again is news (it shows anew). Returns
 * the message covered, or null.
 */
function cover() {
  if (current && held) next() // only an error stays once it has held its time
  covered = current
  return current
}

/** The form is gone: a message the same as the one shown is dropped again. */
function uncover() {
  covered = null
}

/** Done with the message shown (an error waits for this): the next one, if any, shows. */
function dismiss() {
  if (current) next()
}

/** Hide it and forget those waiting, now (e.g. between tests). */
function clear() {
  waiting = []
  covered = null
  next()
}

export const toast = {
  /** What the message shown says; '' when none is. */
  get text() {
    return current?.text ?? ''
  },
  /** 'notice' or 'error'; null when none is shown. */
  get kind() {
    return current?.kind ?? null
  },
  /** The message shown, {text, kind, at (Date.now() when it showed)}, or null: new for each. */
  get message() {
    return current
  },
  show,
  report,
  dismiss,
  cover,
  uncover,
  clear,
}
