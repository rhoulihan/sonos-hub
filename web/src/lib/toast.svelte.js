/**
 * The app's one toast: a short message for a few seconds, shown by Toast.svelte in App.svelte.
 * Any page may set it, also from a request that ends after the page has gone: "Patio isn't
 * responding" is still news. `toast.report` and `toast.show` can be passed around as callbacks.
 */
import { ApiError } from './api.js'
import { errorText } from './format.js'

const SHOWN_MS = 4000

let text = $state('')
let timer

function show(message) {
  text = message
  clearTimeout(timer)
  timer = setTimeout(() => (text = ''), SHOWN_MS)
}

/** A failed request, said briefly; anything that isn't the hub saying no is logged as a bug. */
function report(error) {
  if (!(error instanceof ApiError)) console.error(error)
  show(errorText(error))
}

/** Hide it now (e.g. between tests). */
function clear() {
  clearTimeout(timer)
  text = ''
}

export const toast = {
  /** What it says; '' when hidden. */
  get text() {
    return text
  },
  show,
  report,
  clear,
}
