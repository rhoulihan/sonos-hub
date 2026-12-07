import { describe, expect, test } from 'vitest'
import { ApiError } from './api.js'
import {
  errorText,
  hmmss,
  humanDate,
  invalidFields,
  mss,
  nowPlaying,
  pad2,
  plural,
  sleepLeft,
  spotifyStatus,
  tally,
} from './format.js'

describe('nowPlaying', () => {
  test('station first', () =>
    expect(nowPlaying({ station: 'Example FM', title: 'Song' })).toEqual({
      line1: 'Example FM',
      line2: 'Song',
    }))

  test('nothing playing', () =>
    expect(nowPlaying({})).toEqual({ line1: 'Nothing playing', line2: '' }))

  test('title with artist and album', () =>
    expect(nowPlaying({ title: 'T', artist: 'A', album: 'B' })).toEqual({
      line1: 'T',
      line2: 'A — B',
    }))

  test('a station with no title has an empty second line', () =>
    expect(nowPlaying({ station: 'Example FM', title: null })).toEqual({
      line1: 'Example FM',
      line2: '',
    }))

  test('a title with only an artist', () =>
    expect(nowPlaying({ title: 'T', artist: 'A', album: null })).toEqual({
      line1: 'T',
      line2: 'A',
    }))

  test('the hub sends every field, null when unknown', () =>
    expect(
      nowPlaying({ title: null, artist: null, album: null, art_url: null, uri: null, station: null }),
    ).toEqual({ line1: 'Nothing playing', line2: '' }))

  test('no track at all', () =>
    expect(nowPlaying(undefined)).toEqual({ line1: 'Nothing playing', line2: '' }))
})

describe('errorText', () => {
  test('a speaker that did not answer is named', () =>
    expect(errorText(new ApiError(503, 'unreachable', 'Patio'))).toBe("Patio isn't responding"))

  test('a 503 without a room name', () =>
    expect(errorText(new ApiError(503, 'unreachable'))).toBe("A speaker isn't responding"))

  test('a speaker still adding a long playlist is named, and not as offline', () => {
    expect(errorText(new ApiError(503, 'still_adding', 'Patio'))).toBe(
      'Patio is still adding — it may take a moment',
    )
    expect(errorText(new ApiError(503, 'still_adding'))).toBe(
      'A speaker is still adding — it may take a moment',
    )
  })

  test('the hub could not be reached', () =>
    expect(errorText(new ApiError(0, 'network'))).toBe("Can't reach the hub"))

  test("a reply the hub couldn't read names the room", () =>
    expect(errorText(new ApiError(502, 'speaker_error', 'Patio'))).toBe(
      "Patio sent a reply the hub couldn't read",
    ))

  test('a command the source cannot do', () =>
    expect(errorText(new ApiError(409, 'not_supported'))).toBe(
      "That isn't supported for this source",
    ))

  test('a Discover while one runs', () =>
    expect(errorText(new ApiError(409, 'discover_in_progress'))).toBe(
      'Discovery is already running',
    ))

  test('a beat tapped on a group playing nothing with a URI', () =>
    expect(errorText(new ApiError(409, 'no_track'))).toBe('Nothing is playing to tap along to'))

  test.each([
    [409, 'spotify_not_configured', "Spotify isn't set up on the hub"],
    [409, 'spotify_not_connected', "Spotify isn't connected: connect it in Settings"],
    [
      409,
      'spotify_forbidden',
      "Spotify refused the hub: check the app owner's Premium and the app's user list",
    ],
    [503, 'spotify_busy', "Spotify isn't answering just now: try again in a minute"],
    [502, 'spotify_error', "Spotify sent a reply the hub couldn't read"],
    [409, 'spotify_liked_empty', 'Your Liked Songs is empty'],
  ])("Spotify's %i %s", (status, code, text) =>
    expect(errorText(new ApiError(status, code))).toBe(text))

  test("a failed Spotify sign-in is the hub's reason", () => {
    const reason = 'You declined access in Spotify. Choose Connect to try again.'
    expect(errorText(new ApiError(422, 'spotify_login', null, null, reason))).toBe(reason)
  })

  test("rooms that can't pair: the hub's reason", () => {
    const reason = 'Den is grouped with other rooms: ungroup it first'
    expect(errorText(new ApiError(409, 'cannot_pair', null, null, reason))).toBe(reason)
    expect(errorText(new ApiError(409, 'cannot_pair'))).toBe("Those speakers can't be paired")
  })

  test('a failed Spotify sign-in without a reason', () =>
    expect(errorText(new ApiError(422, 'spotify_login'))).toBe(
      "That sign-in didn't work. Choose Connect to try again.",
    ))

  test.each([
    new ApiError(404, 'unknown_room'),
    new ApiError(404, 'unknown_item'),
    new ApiError(500, 'http_error'),
    new TypeError('a bug'),
  ])('anything else is a short generic message: %s', (error) =>
    expect(errorText(error)).toBe('Something went wrong'))
})

describe('invalidFields', () => {
  const unprocessable = (...fields) =>
    new ApiError(
      422,
      'http_error',
      null,
      fields.map((field) => ({ type: 'value_error', loc: ['body', field], msg: 'bad' })),
    )

  test('the body fields a 422 names', () =>
    expect(invalidFields(unprocessable('url', 'logo_url'))).toEqual(['url', 'logo_url']))

  test('a problem with the body as a whole names no field', () =>
    expect(
      invalidFields(new ApiError(422, 'http_error', null, [{ loc: ['body'], msg: 'bad' }])),
    ).toEqual([]))

  test.each([
    new ApiError(404, 'http_error', null, 'Not Found'),
    new ApiError(503, 'unreachable', 'Patio'),
    new ApiError(422, 'http_error'),
    new TypeError('a bug'),
  ])('anything else names none: %s', (error) => expect(invalidFields(error)).toEqual([]))
})

describe('plural', () => {
  test.each([
    [0, '0 speakers'],
    [1, '1 speaker'],
    [4, '4 speakers'],
  ])('%i', (n, text) => expect(plural(n, 'speaker')).toBe(text))
})

describe('sleepLeft', () => {
  test.each([
    [1800, '30 min'],
    [1741, '30 min'],
    [1740, '29 min'],
    [5400, '90 min'],
    [61, '2 min'],
    [60, '1 min'],
    [1, '1 min'],
  ])('%i s is "%s": whole minutes, rounded up', (seconds, text) =>
    expect(sleepLeft(seconds)).toBe(text))
})

describe('humanDate', () => {
  test.each([
    ['2027-06-06', 'June 6, 2027'],
    ['2027-01-01', 'January 1, 2027'],
    ['2026-12-31', 'December 31, 2026'],
  ])('%s is %s', (iso, text) => expect(humanDate(iso)).toBe(text))
})

describe('spotifyStatus', () => {
  const TODAY = new Date(2026, 11, 6, 21, 30) // December 6, 2026, in the evening (local time)
  const connected = (expires_on, display_name = 'Demo User') => ({
    configured: true,
    connected: true,
    display_name,
    expires_on,
  })

  test('connected: as whom, and the day to reconnect by', () =>
    expect(spotifyStatus(connected('2027-06-06'), TODAY)).toEqual({
      text: 'Connected as Demo User · reconnect by June 6, 2027',
      soon: false,
    }))

  test.each([
    ['2026-12-21', 15, false],
    ['2026-12-20', 14, true],
    ['2026-12-06', 0, true],
    ['2026-11-30', -6, true],
  ])('ending %s (%i days away): soon is %s', (expires_on, _days, soon) =>
    expect(spotifyStatus(connected(expires_on), TODAY).soon).toBe(soon))

  // Calendar days, not hours / 24: in a zone that moves its clocks on March 14, 2027 (as the US
  // does), March 8 at 00:05 to March 23 is 15 days, though only 14 days and 23 hours.
  test('days are counted in calendar days, across a change of clocks', () =>
    expect(spotifyStatus(connected('2027-03-23'), new Date(2027, 2, 8, 0, 5)).soon).toBe(false))

  test('connected with no name', () =>
    expect(spotifyStatus(connected('2027-06-06', null), TODAY).text).toBe(
      'Connected · reconnect by June 6, 2027',
    ))

  test('not connected', () =>
    expect(
      spotifyStatus(
        { configured: true, connected: false, display_name: null, expires_on: null },
        TODAY,
      ),
    ).toEqual({ text: 'Not connected', soon: false }))

  test('not set up', () =>
    expect(
      spotifyStatus(
        { configured: false, connected: false, display_name: null, expires_on: null },
        TODAY,
      ),
    ).toEqual({
      text: "Not set up: add SONOS_HUB_SPOTIFY_CLIENT_ID to the hub's .env",
      soon: false,
    }))
})

describe('tally', () => {
  test('a count for the display, in capitals: one, several, and more to come', () => {
    expect(tally(1, 'song')).toBe('1 SONG')
    expect(tally(0, 'song')).toBe('0 SONGS')
    expect(tally(4, 'item')).toBe('4 ITEMS')
    expect(tally(50, 'song', true)).toBe('50+ SONGS')
    expect(tally(1, 'song', true)).toBe('1+ SONGS')
  })
})

describe('mss', () => {
  test.each([
    [192, '3:12'],
    [0, '0:00'],
    [59, '0:59'],
    [600, '10:00'],
    [3725, '62:05'],
    [191.6, '3:11'],
  ])('%s s is "%s": minutes, then whole seconds', (seconds, text) =>
    expect(mss(seconds)).toBe(text))
})

describe('hmmss', () => {
  test.each([
    [5530, '1:32:10'],
    [524, '0:08:44'],
    [0, '0:00:00'],
    [36000, '10:00:00'],
    [59.9, '0:00:59'],
  ])('%s s is "%s": hours, minutes, then whole seconds', (seconds, text) =>
    expect(hmmss(seconds)).toBe(text))
})

describe('pad2', () => {
  test.each([
    [3, '03'],
    [0, '00'],
    [23, '23'],
    [100, '100'],
  ])('%i is "%s": at least two digits', (n, text) => expect(pad2(n)).toBe(text))
})
