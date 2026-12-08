/**
 * Which channel strip on Rooms has its room controls open (CONTROLS): at most one across the
 * page, named by its group's coordinator (the strip's key), or null. Opening one closes any other.
 */

let open = $state(null)

export const controls = {
  /** The coordinator whose strip's controls are open, or null. */
  get open() {
    return open
  },
  /** Open strip `coord`'s controls; any other strip's close. */
  show(coord) {
    open = coord
  },
  /** Close strip `coord`'s controls, if they are the ones open (another strip's stay). */
  hide(coord) {
    if (open === coord) open = null
  },
  /** None open (e.g. between tests). */
  reset() {
    open = null
  },
}
