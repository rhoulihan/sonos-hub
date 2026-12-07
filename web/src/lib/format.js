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
  ['no_track', 'Nothing is playing to tap along to'],
])

// Spotify's errors, by error code, whatever the status (spotify_busy is a 503 with no room).
const SPOTIFY = new Map([
  ['spotify_not_configured', "Spotify isn't set up on the hub"],
  ['spotify_not_connected', "Spotify isn't connected: connect it in Settings"],
  [
    'spotify_forbidden',
    "Spotify refused the hub: check the app owner's Premium and the app's user list",
  ],
  ['spotify_busy', "Spotify isn't answering just now: try again in a minute"],
  ['spotify_error', "Spotify sent a reply the hub couldn't read"],
  ['spotify_liked_empty', 'Your Liked Songs is empty'],
])

/**
 * A failed request, for a toast. A failed Spotify sign-in is the hub's reason (what to do next),
 * and so is a pairing it refused (why).
 */
export function errorText(error) {
  if (!(error instanceof ApiError)) return 'Something went wrong'
  if (error.error === 'spotify_login') {
    return error.reason || "That sign-in didn't work. Choose Connect to try again."
  }
  if (error.error === 'cannot_pair') return error.reason || "Those speakers can't be paired"
  if (SPOTIFY.has(error.error)) return SPOTIFY.get(error.error)
  // It took a long add (a big playlist) and hasn't answered yet: it isn't offline.
  if (error.error === 'still_adding') {
    return `${error.room ?? 'A speaker'} is still adding — it may take a moment`
  }
  if (error.status === 503) return `${error.room ?? 'A speaker'} isn't responding`
  if (error.status === 502 && error.error === 'speaker_error') {
    return `${error.room ?? 'A speaker'} sent a reply the hub couldn't read`
  }
  if (error.status === 0) return "Can't reach the hub"
  return (error.status === 409 && CONFLICTS.get(error.error)) || 'Something went wrong'
}

/** A sleep timer's time left, in whole minutes rounded up: sleepLeft(1741) is "30 min". */
export const sleepLeft = (seconds) => `${Math.ceil(seconds / 60)} min`

/** A number in at least two digits: pad2(3) is "03", pad2(100) "100". */
export const pad2 = (n) => String(n).padStart(2, '0')

/** A track's length as m:ss, in whole seconds: mss(192) is "3:12"; an hour stays in minutes. */
export function mss(seconds) {
  const s = Math.floor(seconds)
  return `${Math.floor(s / 60)}:${pad2(s % 60)}`
}

/** A longer time as h:mm:ss, in whole seconds: hmmss(5530) is "1:32:10", hmmss(524) "0:08:44". */
export function hmmss(seconds) {
  const s = Math.floor(seconds)
  return `${Math.floor(s / 3600)}:${pad2(Math.floor(s / 60) % 60)}:${pad2(s % 60)}`
}

/** A count and its noun: plural(1, 'speaker') is "1 speaker", plural(4, 'speaker') "4 speakers". */
export const plural = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`

/** A count for the display, in capitals: '1 SONG', '4 SONGS'; '50+ SONGS' when more are to come. */
export const tally = (n, noun, more = false) =>
  (more ? `${n}+ ${noun}s` : plural(n, noun)).toUpperCase()

/** The request body's fields a 422 says were refused, e.g. ['url']; none for any other error. */
export function invalidFields(error) {
  const detail = error instanceof ApiError && error.status === 422 ? error.detail : null
  if (!Array.isArray(detail)) return []
  return detail.filter((d) => d.loc?.[0] === 'body' && d.loc.length > 1).map((d) => d.loc[1])
}

const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
]
const DAY_MS = 24 * 60 * 60 * 1000
const SOON_DAYS = 14 // a sign-in ending within this many days is due to be renewed

/** An ISO day as people write it: humanDate('2027-06-06') is "June 6, 2027". */
export function humanDate(iso) {
  const [year, month, day] = iso.split('-').map(Number)
  return `${MONTHS[month - 1]} ${day}, ${year}`
}

/**
 * The Spotify card's status line, from the hub's status ({configured, connected, display_name,
 * expires_on}), and whether the sign-in ends within 14 days of `today` (or has ended): `soon`.
 */
export function spotifyStatus(status, today = new Date()) {
  if (!status.configured) {
    return { text: "Not set up: add SONOS_HUB_SPOTIFY_CLIENT_ID to the hub's .env", soon: false }
  }
  if (!status.connected) return { text: 'Not connected', soon: false }
  const who = status.display_name ? `Connected as ${status.display_name}` : 'Connected'
  // Whole calendar days: both days as UTC midnights, so a change of clocks can't shift them.
  const [year, month, day] = status.expires_on.split('-').map(Number)
  const ends = Date.UTC(year, month - 1, day)
  const now = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())
  return {
    text: `${who} · reconnect by ${humanDate(status.expires_on)}`,
    soon: (ends - now) / DAY_MS <= SOON_DAYS,
  }
}
