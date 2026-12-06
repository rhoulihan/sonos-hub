/** Text for the UI: what a group plays, and what went wrong. */
import { ApiError } from './api.js'

/** A group's track as a card's two lines: a station's name first, else the title. */
export function nowPlaying(track) {
  const { station, title, artist, album } = track ?? {}
  if (station) return { line1: station, line2: title ?? '' }
  if (title) return { line1: title, line2: [artist, album].filter(Boolean).join(' — ') }
  return { line1: 'Nothing playing', line2: '' }
}

/** A failed command, for a toast. */
export function errorText(error) {
  if (error instanceof ApiError && error.status === 503) {
    return `${error.room ?? 'A speaker'} isn't responding`
  }
  if (error instanceof ApiError && error.status === 0) return "Can't reach the hub"
  return 'Something went wrong'
}
