/** The hub's REST API: `call()`, and one helper per route. */
import { focus } from './focus.svelte.js'

/**
 * A request the hub refused, or one that never reached it.
 * `status` is the HTTP status (0 when the hub could not be reached), `error` the hub's code
 * (`unreachable`, `still_adding`, `speaker_error`, `partly_renamed`, `unknown_room`,
 * `unknown_item`, `not_supported`, `cannot_pair`, `discover_in_progress`, `spotify_*`;
 * `http_error` when the reply has none, as for a 422; `network` for status 0), and `room` the name
 * of the speaker that did not answer or is still adding Spotify music it took (503), whose reply
 * the hub couldn't read or that a rename left partly renamed (502), else null.
 * `detail` is the reply's `detail`, if any: on a 422, FastAPI's list of the request fields it
 * refused (`{loc: ['body', 'url'], type, ...}`).
 * `reason` is the reply's `reason`, if any: a sentence for the user, saying what to do next after a
 * failed Spotify sign-in (422 `spotify_login`), or why two rooms can't pair or a room is no pair to
 * separate (409 `cannot_pair`).
 */
export class ApiError extends Error {
  constructor(status, error, room = null, detail = null, reason = null) {
    super(room ? `${error}: ${room}` : `${error} (${status})`)
    this.name = 'ApiError'
    this.status = status
    this.error = error
    this.room = room
    this.detail = detail
    this.reason = reason
  }
}

async function readJson(response) {
  const text = await response.text()
  return text ? JSON.parse(text) : null // a 204 has no body
}

/** A group's requests: /api/groups/{coord}/…, the coordinator's id URL-encoded. */
const GROUP_PATH = /^\/api\/groups\/([^/?#]+)\//

/** The group `path` is a request to, or null. */
function groupOf(path) {
  const id = GROUP_PATH.exec(path)?.[1]
  if (id == null) return null
  try {
    return decodeURIComponent(id)
  } catch {
    return null
  }
}

/**
 * Send a request; resolve to the reply's JSON, or null when it has none. A request to a group
 * marks it as the one last controlled (focus.touch), as it is sent: every control on a group
 * goes through here.
 */
export async function call(method, path, body) {
  const group = groupOf(path)
  if (group != null) focus.touch(group)
  const init = { method }
  if (body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' }
    init.body = JSON.stringify(body)
  }
  let response
  try {
    response = await fetch(path, init)
  } catch {
    throw new ApiError(0, 'network')
  }
  if (!response.ok) {
    const reply = await readJson(response).catch(() => null) // e.g. a proxy's HTML error page
    throw new ApiError(
      response.status,
      reply?.error ?? 'http_error',
      reply?.room ?? null,
      reply?.detail ?? null,
      reply?.reason ?? null,
    )
  }
  return readJson(response)
}

/** A path with each interpolated id URL-encoded: path`/api/groups/${coord}/play`. */
function path(strings, ...ids) {
  return strings.reduce((out, s, i) => out + encodeURIComponent(ids[i - 1]) + s)
}

export const getHealth = () => call('GET', '/api/health')
// The hub's own settings: {tempo_lookup}, whether it looks up song tempos on Deezer (sending the
// title and artist there). patchSettings changes those it is given.
export const getSettings = () => call('GET', '/api/settings')
export const patchSettings = (changes) => call('PATCH', '/api/settings', changes)
export const getState = () => call('GET', '/api/state')
export const discover = () => call('POST', '/api/discover')

// Group commands go to the group's coordinator.
export const play = (coord) => call('POST', path`/api/groups/${coord}/play`)
export const pause = (coord) => call('POST', path`/api/groups/${coord}/pause`)
export const next = (coord) => call('POST', path`/api/groups/${coord}/next`)
export const previous = (coord) => call('POST', path`/api/groups/${coord}/previous`)
export const setGroupVolume = (coord, volume) =>
  call('POST', path`/api/groups/${coord}/volume`, { volume })
// A group's play modes, as the state has them: shuffle (true or false) and repeat ('off', 'all' or
// 'one': the track playing) go together, and a stream has neither (409 not_supported); crossfade
// is on or off. A sleep timer runs 1 to 180 minutes from now; null cancels it.
export const setPlayMode = (coord, shuffle, repeat) =>
  call('POST', path`/api/groups/${coord}/playmode`, { shuffle, repeat })
export const setCrossfade = (coord, on) => call('POST', path`/api/groups/${coord}/crossfade`, { on })
export const setSleepTimer = (coord, minutes) =>
  call('POST', path`/api/groups/${coord}/sleep`, { minutes })
// A beat tapped on the display's TAP key: the tempo (40 to 250 bpm) and when a beat fell, by the
// hub's clock (epoch s, within a day of it). The beat holds for the track until it changes,
// pauses or is sought; 409 no_track when the group plays nothing with a URI.
export const tapBeat = (coord, bpm, beatEpoch) =>
  call('POST', path`/api/groups/${coord}/beat`, { bpm, beat_epoch: beatEpoch })

export const setRoomVolume = (uuid, volume) =>
  call('POST', path`/api/rooms/${uuid}/volume`, { volume })
export const setMute = (uuid, muted) => call('POST', path`/api/rooms/${uuid}/mute`, { muted })
export const join = (uuid, coordinator) =>
  call('POST', path`/api/rooms/${uuid}/join`, { coordinator })
export const unjoin = (uuid) => call('POST', path`/api/rooms/${uuid}/unjoin`)
/** Rename the room on its speakers (the Sonos app shows the new name too): 1 to 30 characters. */
export const renameRoom = (uuid, name) => call('POST', path`/api/rooms/${uuid}/name`, { name })
// A room's settings, read from its speaker: {bass, treble (-10 to 10), loudness, balance (-100
// left to 100 right), status_light, buttons_locked, line_in}. line_in is null when the speaker has
// no line-in socket, else {name, level (1 to 10), autoplay_room_uuid, autoplay_volume (0 to 100),
// autoplay_include_linked, autoplay_stored_volume (kept for autoplay, used or not)}; its four
// autoplay fields are all null while the hub doesn't offer autoplay, and setting one is then a 409.
// updateRoomSettings sends any of them but the stored volume: a null autoplay_room_uuid turns
// autoplay off, a null autoplay_volume leaves the volume as it is.
export const getRoomSettings = (uuid) => call('GET', path`/api/rooms/${uuid}/settings`)
export const updateRoomSettings = (uuid, changes) =>
  call('PATCH', path`/api/rooms/${uuid}/settings`, changes)
export const party = () => call('POST', '/api/party')
// Stereo pairs. Two rooms of one model, each online and on its own, become one room: `left` plays
// the left channel and names it. Separating a pair makes it two rooms again, and resolves to the
// right one, {room, name, same_name}: its uuid and name (null if the hub can't tell), and whether
// it still has the pair's name because the hub couldn't give it its own back. Rooms that can't
// pair, or a room that is no pair: 409 cannot_pair, with the reason.
export const createPair = (left, right) => call('POST', '/api/pairs', { left, right })
export const separatePair = (uuid) => call('DELETE', path`/api/pairs/${uuid}`)

export const getFavorites = () => call('GET', '/api/favorites')
export const playFavorite = (coord, id) => call('POST', path`/api/groups/${coord}/favorite`, { id })

// A station is {name, url, logo_url?}; adding or updating one resolves to the saved station.
export const getStations = () => call('GET', '/api/stations')
export const addStation = (station) => call('POST', '/api/stations', station)
export const updateStation = (id, station) => call('PUT', path`/api/stations/${id}`, station)
export const deleteStation = (id) => call('DELETE', path`/api/stations/${id}`)
export const playStation = (coord, id) => call('POST', path`/api/groups/${coord}/station`, { id })

// The household's Sonos alarms, as the speakers keep them (they go off even when the hub is off).
// An alarm is {id, room_uuid, start ('HH:MM'), days (of 'MO' to 'SU', in that order; none: once),
// enabled, volume (0 to 100), include_linked, source, duration ('HH:MM', or null: until stopped)}.
// Its source is {kind, id, title}: kind 'favorite' (id: a Sonos favorite's), 'station' (id: a
// station's), 'chime', 'queue' (its room's own queue) or 'other' (set in the Sonos app; sent back,
// the alarm keeps it). getAlarms resolves to {alarms, unreadable}: the alarms the hub can read, and
// how many more it can't (set in the Sonos app in a way it doesn't know; never listed, so never
// changed). Adding one resolves to {id}. An alarm that is gone (or unreadable): 404 unknown_item; a
// room or source the hub doesn't know: 422 on room_uuid or source; another alarm for that room at
// that time: 409 not_supported.
export const getAlarms = () => call('GET', '/api/alarms')
export const addAlarm = (alarm) => call('POST', '/api/alarms', alarm)
export const updateAlarm = (id, alarm) => call('PUT', path`/api/alarms/${id}`, alarm)
export const deleteAlarm = (id) => call('DELETE', path`/api/alarms/${id}`)
/** Turn alarm `id` on or off, and change nothing else (the speakers' alarm is read and kept). */
export const setAlarmEnabled = (id, enabled) => call('PATCH', path`/api/alarms/${id}`, { enabled })

export const getQueue = (coord) => call('GET', path`/api/groups/${coord}/queue`)
export const playFromQueue = (coord, index) =>
  call('POST', path`/api/groups/${coord}/queue/play`, { index })
export const moveInQueue = (coord, index, newIndex) =>
  call('POST', path`/api/groups/${coord}/queue/move`, { index, new_index: newIndex })
export const removeFromQueue = (coord, index) =>
  call('DELETE', path`/api/groups/${coord}/queue/${index}`)
export const clearQueue = (coord) => call('DELETE', path`/api/groups/${coord}/queue`)

// Spotify's sign-in. The status is {configured, connected, display_name, expires_on}; login
// resolves to {url}, Spotify's consent page; complete takes the address Spotify sent the browser
// to and resolves to {display_name}.
export const getSpotifyStatus = () => call('GET', '/api/spotify/status')
export const spotifyLogin = () => call('POST', '/api/spotify/login')
export const spotifyComplete = (pasted) => call('POST', '/api/spotify/complete', { pasted })
export const spotifyLogout = () => call('POST', '/api/spotify/logout')

// Spotify's library. A list ('recent', 'playlists', 'albums' or 'liked') resolves to a page,
// {items, next_offset}: next_offset is where the next page starts, or null on the last (Recent
// is one page). An item is {uri, kind, title, subtitle, art_url}. A search resolves to {tracks,
// albums, playlists}, up to 10 items each. playSpotify plays an item (uri 'liked': Liked Songs)
// on a group: mode 'replace' (in place of the queue), 'next' or 'end' (queued). The hub keeps
// the item's title, subtitle and art with the play, for Recent.
export const getSpotifyList = (list, offset = 0) =>
  call('GET', path`/api/spotify/${list}` + (offset ? `?offset=${offset}` : ''))
export const searchSpotify = (q) => call('GET', `/api/spotify/search?q=${encodeURIComponent(q)}`)
export const playSpotify = (coord, item, mode) =>
  call('POST', path`/api/groups/${coord}/spotify`, {
    uri: item.uri,
    mode,
    title: clip(item.title),
    subtitle: clip(item.subtitle),
    art_url: art(item.art_url),
  })

// What the hub keeps with a play: text of 1-200 characters once trimmed, and art at an https://
// URL of 1000 at most. Text is trimmed and cut, and other art left out, so a play never fails over
// what Recent shows.

/** `text` trimmed and cut to 200 characters (not UTF-16 units: an emoji is one); null if blank. */
function clip(text) {
  const chars = Array.from((text ?? '').trim())
  return chars.length ? chars.slice(0, 200).join('') : null
}

/** `url` if the hub takes it as art, else null. */
const art = (url) => (/^https:\/\/\S+$/.test(url ?? '') && url.length <= 1000 ? url : null)
