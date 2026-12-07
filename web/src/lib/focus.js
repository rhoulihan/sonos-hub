/** Which group the display shows: pure, so it can be tested at any time of day. */

/** How long the group you last controlled keeps the display: 3 minutes. */
export const TOUCH_HOLDS_MS = 180000
/** How long each playing group has the display when it rotates. */
export const ROTATE_MS = 20000

/**
 * The coordinator of the group the display shows, or null for none (the idle screens). The first
 * of these that applies:
 * 1. `routeCoord`, the group the page is for (Music, Queue), when that group exists;
 * 2. off the TV, the group last controlled (`touched`, {coord, at}) within 3 minutes, when it
 *    still exists (one that dissolved gives way);
 * 3. the PLAYING groups, by coordinator, in turn: index floor(nowMs / 20000) % their number;
 * 4. null.
 * The TV has no touch screen: nothing on it is "last controlled", so it rotates.
 */
export function shownGroup({ groups, routeCoord, touched, nowMs, isTV }) {
  const all = groups ?? []
  const exists = (coord) => coord != null && all.some((g) => g.coordinator_uuid === coord)
  if (exists(routeCoord)) return routeCoord
  if (!isTV && touched && nowMs - touched.at < TOUCH_HOLDS_MS && exists(touched.coord)) {
    return touched.coord
  }
  const playing = all
    .filter((g) => g.transport === 'PLAYING')
    .map((g) => g.coordinator_uuid)
    .sort()
  if (!playing.length) return null
  return playing[Math.floor(nowMs / ROTATE_MS) % playing.length]
}
