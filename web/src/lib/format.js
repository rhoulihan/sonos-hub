/** Text for the UI: what a group plays, and what went wrong. */
import { ApiError } from './api.js'

/** A group's track as a card's two lines: a station's name first, else the title. */
export function nowPlaying(track) {
  const { station, title, artist, album } = track ?? {}
  if (station) return { line1: station, line2: title ?? '' }
  if (title) return { line1: title, line2: [artist, album].filter(Boolean).join(' — ') }
  return { line1: 'Nothing playing', line2: '' }
}

// The hub's 409s, by error code.
const CONFLICTS = new Map([
  ['not_supported', "That isn't supported for this source"],
  ['discover_in_progress', 'Discovery is already running'],
])

/** A failed request, for a toast. */
export function errorText(error) {
  if (!(error instanceof ApiError)) return 'Something went wrong'
  if (error.status === 503) return `${error.room ?? 'A speaker'} isn't responding`
  if (error.status === 502 && error.error === 'speaker_error') {
    return `${error.room ?? 'A speaker'} sent a reply the hub couldn't read`
  }
  if (error.status === 0) return "Can't reach the hub"
  return (error.status === 409 && CONFLICTS.get(error.error)) || 'Something went wrong'
}

/** A count and its noun: plural(1, 'speaker') is "1 speaker", plural(4, 'speaker') "4 speakers". */
export const plural = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`

/** The request body's fields a 422 says were refused, e.g. ['url']; none for any other error. */
export function invalidFields(error) {
  const detail = error instanceof ApiError && error.status === 422 ? error.detail : null
  if (!Array.isArray(detail)) return []
  return detail.filter((d) => d.loc?.[0] === 'body' && d.loc.length > 1).map((d) => d.loc[1])
}
