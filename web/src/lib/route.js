/**
 * The page a location hash names: #/ Rooms, #/pick/:coord Picker, #/queue/:coord Queue,
 * #/settings Settings. Anything else is Rooms.
 */
export function parseRoute(hash) {
  const path = hash.replace(/^#/, '')
  const group = path.match(/^\/(pick|queue)\/([^/]+)$/)
  if (group) {
    try {
      return { name: group[1], coord: decodeURIComponent(group[2]) }
    } catch {
      return { name: 'rooms' } // a malformed %-escape
    }
  }
  if (path === '/settings') return { name: 'settings' }
  return { name: 'rooms' }
}
