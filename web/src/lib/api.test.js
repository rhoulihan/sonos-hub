import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import * as api from './api.js'
import { ApiError, call } from './api.js'

let fetch

const json = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

beforeEach(() => {
  fetch = vi.fn(async () => new Response(null, { status: 204 }))
  vi.stubGlobal('fetch', fetch)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('call', () => {
  test('sends a JSON body', async () => {
    await call('POST', '/api/rooms/R1/volume', { volume: 30 })
    const [path, init] = fetch.mock.calls[0]
    expect(path).toBe('/api/rooms/R1/volume')
    expect(init.method).toBe('POST')
    expect(init.headers['Content-Type']).toBe('application/json')
    expect(JSON.parse(init.body)).toEqual({ volume: 30 })
  })

  test('sends no body when given none', async () => {
    await call('POST', '/api/party')
    const [, init] = fetch.mock.calls[0]
    expect(init.body).toBeUndefined()
    expect(init.headers?.['Content-Type']).toBeUndefined()
  })

  test('a 204 resolves to null', async () => {
    await expect(call('POST', '/api/party')).resolves.toBe(null)
  })

  test('a JSON reply is parsed', async () => {
    fetch.mockResolvedValue(json(201, { id: 7, name: 'Example FM' }))
    await expect(call('POST', '/api/stations', { name: 'Example FM' })).resolves.toEqual({
      id: 7,
      name: 'Example FM',
    })
  })

  test('ApiError carries room on 503', async () => {
    fetch.mockResolvedValue(json(503, { error: 'unreachable', room: 'Patio' }))
    const e = await call('POST', '/api/groups/R1/play').catch((e) => e)
    expect(e).toBeInstanceOf(ApiError)
    expect(e).toBeInstanceOf(Error)
    expect(e.status).toBe(503)
    expect(e.error).toBe('unreachable')
    expect(e.room).toBe('Patio')
  })

  test.each([
    [404, { error: 'unknown_room' }, 'unknown_room'],
    [409, { error: 'discover_in_progress' }, 'discover_in_progress'],
    [409, { error: 'not_supported' }, 'not_supported'],
  ])('a %i carries its error code', async (status, body, error) => {
    fetch.mockResolvedValue(json(status, body))
    const e = await call('POST', '/api/x').catch((e) => e)
    expect(e).toMatchObject({ status, error, room: null })
  })

  test('an error without an error code, like a 422, is http_error', async () => {
    fetch.mockResolvedValue(json(422, { detail: [{ msg: 'bad' }] }))
    const e = await call('POST', '/api/rooms/R1/volume', { volume: 'loud' }).catch((e) => e)
    expect(e).toMatchObject({ status: 422, error: 'http_error', room: null })
  })

  test("a 422 carries FastAPI's detail: which fields were refused", async () => {
    const detail = [{ type: 'value_error', loc: ['body', 'url'], msg: 'Value error, bad' }]
    fetch.mockResolvedValue(json(422, { detail }))
    const e = await call('POST', '/api/stations', { name: 'x', url: 'ftp://x' }).catch((e) => e)
    expect(e.detail).toEqual(detail)
  })

  test("a failed Spotify sign-in carries the hub's reason, for the user", async () => {
    const reason = 'That address is from an earlier sign-in, or more than 10 minutes old.'
    fetch.mockResolvedValue(json(422, { error: 'spotify_login', reason }))
    const e = await call('POST', '/api/spotify/complete', { pasted: 'x' }).catch((e) => e)
    expect(e).toMatchObject({ status: 422, error: 'spotify_login', reason })
    expect(e.message).not.toContain(reason) // the message is the code, as for any error
  })

  test('an error reply without a reason has none', async () => {
    fetch.mockResolvedValue(json(409, { error: 'spotify_not_connected' }))
    const e = await call('GET', '/api/spotify/recent').catch((e) => e)
    expect(e.reason).toBeNull()
  })

  test('an error reply without a detail has none', async () => {
    fetch.mockResolvedValue(json(503, { error: 'unreachable', room: 'Patio' }))
    const e = await call('POST', '/api/groups/R1/play').catch((e) => e)
    expect(e.detail).toBeNull()
  })

  test('an error with a body that is not JSON is still an ApiError', async () => {
    fetch.mockResolvedValue(new Response('<html>Bad Gateway</html>', { status: 502 }))
    const e = await call('GET', '/api/state').catch((e) => e)
    expect(e).toBeInstanceOf(ApiError)
    expect(e).toMatchObject({ status: 502, error: 'http_error', room: null })
  })

  test('a network failure is an ApiError with status 0', async () => {
    fetch.mockRejectedValue(new TypeError('Failed to fetch'))
    const e = await call('GET', '/api/state').catch((e) => e)
    expect(e).toBeInstanceOf(ApiError)
    expect(e).toMatchObject({ status: 0, error: 'network', room: null })
  })
})

// One helper per REST route: [helper, args, method, path, body]
const routes = [
  ['getHealth', [], 'GET', '/api/health'],
  ['getState', [], 'GET', '/api/state'],
  ['discover', [], 'POST', '/api/discover'],
  ['play', ['R1'], 'POST', '/api/groups/R1/play'],
  ['pause', ['R1'], 'POST', '/api/groups/R1/pause'],
  ['next', ['R1'], 'POST', '/api/groups/R1/next'],
  ['previous', ['R1'], 'POST', '/api/groups/R1/previous'],
  ['setGroupVolume', ['R1', 40], 'POST', '/api/groups/R1/volume', { volume: 40 }],
  [
    'setPlayMode',
    ['R1', true, 'one'],
    'POST',
    '/api/groups/R1/playmode',
    { shuffle: true, repeat: 'one' },
  ],
  ['setCrossfade', ['R1', false], 'POST', '/api/groups/R1/crossfade', { on: false }],
  ['setSleepTimer', ['R1', 30], 'POST', '/api/groups/R1/sleep', { minutes: 30 }],
  ['setSleepTimer', ['R1', null], 'POST', '/api/groups/R1/sleep', { minutes: null }],
  ['setRoomVolume', ['R2', 25], 'POST', '/api/rooms/R2/volume', { volume: 25 }],
  ['setMute', ['R2', true], 'POST', '/api/rooms/R2/mute', { muted: true }],
  ['join', ['R2', 'R1'], 'POST', '/api/rooms/R2/join', { coordinator: 'R1' }],
  ['unjoin', ['R2'], 'POST', '/api/rooms/R2/unjoin'],
  ['renameRoom', ['R2', 'Study'], 'POST', '/api/rooms/R2/name', { name: 'Study' }],
  ['getRoomSettings', ['R2'], 'GET', '/api/rooms/R2/settings'],
  [
    'updateRoomSettings',
    ['R2', { bass: 3, line_in: { autoplay_room_uuid: null } }],
    'PATCH',
    '/api/rooms/R2/settings',
    { bass: 3, line_in: { autoplay_room_uuid: null } },
  ],
  ['party', [], 'POST', '/api/party'],
  ['createPair', ['R1', 'R2'], 'POST', '/api/pairs', { left: 'R1', right: 'R2' }],
  ['separatePair', ['R1'], 'DELETE', '/api/pairs/R1'],
  ['getFavorites', [], 'GET', '/api/favorites'],
  ['playFavorite', ['R1', 'FV:2/3'], 'POST', '/api/groups/R1/favorite', { id: 'FV:2/3' }],
  ['getStations', [], 'GET', '/api/stations'],
  [
    'addStation',
    [{ name: 'Example FM', url: 'http://example.com/s', logo_url: null }],
    'POST',
    '/api/stations',
    { name: 'Example FM', url: 'http://example.com/s', logo_url: null },
  ],
  [
    'updateStation',
    [7, { name: 'Example FM', url: 'http://example.com/s' }],
    'PUT',
    '/api/stations/7',
    { name: 'Example FM', url: 'http://example.com/s' },
  ],
  ['deleteStation', [7], 'DELETE', '/api/stations/7'],
  ['playStation', ['R1', 7], 'POST', '/api/groups/R1/station', { id: 7 }],
  ['getAlarms', [], 'GET', '/api/alarms'],
  ['addAlarm', [{ start: '07:00' }], 'POST', '/api/alarms', { start: '07:00' }],
  ['updateAlarm', [4, { start: '07:00' }], 'PUT', '/api/alarms/4', { start: '07:00' }],
  ['deleteAlarm', [4], 'DELETE', '/api/alarms/4'],
  ['setAlarmEnabled', [4, false], 'PATCH', '/api/alarms/4', { enabled: false }],
  ['getQueue', ['R1'], 'GET', '/api/groups/R1/queue'],
  ['playFromQueue', ['R1', 3], 'POST', '/api/groups/R1/queue/play', { index: 3 }],
  ['moveInQueue', ['R1', 3, 0], 'POST', '/api/groups/R1/queue/move', { index: 3, new_index: 0 }],
  ['removeFromQueue', ['R1', 3], 'DELETE', '/api/groups/R1/queue/3'],
  ['clearQueue', ['R1'], 'DELETE', '/api/groups/R1/queue'],
  ['getSpotifyStatus', [], 'GET', '/api/spotify/status'],
  ['spotifyLogin', [], 'POST', '/api/spotify/login'],
  [
    'spotifyComplete',
    ['http://127.0.0.1:8888/callback?code=c&state=s'],
    'POST',
    '/api/spotify/complete',
    { pasted: 'http://127.0.0.1:8888/callback?code=c&state=s' },
  ],
  ['spotifyLogout', [], 'POST', '/api/spotify/logout'],
  ['getSpotifyList', ['recent'], 'GET', '/api/spotify/recent'],
  ['getSpotifyList', ['playlists', 0], 'GET', '/api/spotify/playlists'],
  ['getSpotifyList', ['liked', 50], 'GET', '/api/spotify/liked?offset=50'],
  ['searchSpotify', ['jazz & blues'], 'GET', '/api/spotify/search?q=jazz%20%26%20blues'],
  [
    'playSpotify',
    ['R1', 'spotify:playlist:example', 'next'],
    'POST',
    '/api/groups/R1/spotify',
    { uri: 'spotify:playlist:example', mode: 'next' },
  ],
]

describe('route helpers', () => {
  test.each(routes)('%s', async (helper, args, method, path, body) => {
    await api[helper](...args)
    const [sentPath, init] = fetch.mock.calls[0]
    expect(sentPath).toBe(path)
    expect(init.method).toBe(method)
    expect(init.body === undefined ? undefined : JSON.parse(init.body)).toEqual(body)
  })

  test('ids in the path are URL-encoded', async () => {
    await api.play('R 1/x')
    expect(fetch.mock.calls[0][0]).toBe('/api/groups/R%201%2Fx/play')
  })

  test('a GET helper resolves to the reply', async () => {
    fetch.mockResolvedValue(json(200, [{ id: 'FV:2/3', title: 'Example', art_url: null }]))
    await expect(api.getFavorites()).resolves.toEqual([
      { id: 'FV:2/3', title: 'Example', art_url: null },
    ])
  })
})
