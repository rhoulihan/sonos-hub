/**
 * The group last controlled from this screen, for shownGroup (focus.js): every request to
 * /api/groups/{coord}/… marks it (lib/api.js), so every control on a group does. And whether
 * this is the TV, which has no touch screen and gets the display at 10 fps.
 */

let touched = $state(null) // {coord, at}: the group and when (ms), or null

export const focus = {
  /** The group last controlled, {coord, at (Date.now() ms)}, or null. */
  get touched() {
    return touched
  },
  /** Group `coord` was just controlled. */
  touch(coord) {
    touched = { coord, at: Date.now() }
  },
  /** Samsung's Tizen TV browser (or another smart TV's). */
  isTV: typeof navigator !== 'undefined' && /Tizen|SMART-TV/i.test(navigator.userAgent),
  /** Forget the last touch (e.g. between tests). */
  reset() {
    touched = null
  },
}
