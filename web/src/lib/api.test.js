import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import * as api from './api.js'
import { ApiError, call } from './api.js'
import { focus } from './focus.svelte.js'

let fetch

const json = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

beforeEach(() => {
  fetch = vi.fn(async () => new Response(null, { status: 204 }))
  vi.stubGlobal('fetch', fetch)
})

afterEach(() => {
  vi.unstubAllGlobals()
  focus.reset()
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
  ['getSettings', [], 'GET', '/api/settings'],
  ['patchSettings', [{ tempo_lookup: false }], 'PATCH', '/api/settings', { tempo_lookup: false }],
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
    [
      'R1',
      {
        uri: 'spotify:playlist:example',
        kind: 'playlist',
        title: 'Example Mix',
        subtitle: 'Demo User',
        art_url: 'https://images.example.com/mix.jpg',
      },
      'next',
    ],
    'POST',
    '/api/groups/R1/spotify',
    {
      uri: 'spotify:playlist:example',
      mode: 'next',
      title: 'Example Mix',
      subtitle: 'Demo User',
      art_url: 'https://images.example.com/mix.jpg',
    },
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

  describe('playSpotify sends the tile for Recent, as the hub takes it', () => {
    const sent = async (item) => {
      await api.playSpotify('R1', { uri: 'spotify:track:example', kind: 'track', ...item }, 'end')
      return JSON.parse(fetch.mock.calls.at(-1)[1].body)
    }

    test('Liked Songs, as its tile has it', async () => {
      const liked = { uri: 'liked', title: 'Play Liked Songs', subtitle: null, art_url: null }
      expect(await sent(liked)).toEqual({
        uri: 'liked',
        mode: 'end',
        title: 'Play Liked Songs',
        subtitle: null,
        art_url: null,
      })
    })

    test('a title or subtitle over 200 characters is cut to 200, by character', async () => {
      const body = await sent({ title: '🎵'.repeat(201), subtitle: 'a'.repeat(250) })
      expect(body.title).toBe('🎵'.repeat(200)) // 400 UTF-16 units, 200 characters
      expect(body.subtitle).toBe('a'.repeat(200))
    })

    test('a title or subtitle is trimmed, and a blank one is null', async () => {
      expect(await sent({ title: '  Example Mix ', subtitle: ' Demo User ' })).toMatchObject({
        title: 'Example Mix',
        subtitle: 'Demo User',
      })
      expect(await sent({ title: ' \t ', subtitle: '   ' })).toMatchObject({
        title: null,
        subtitle: null,
      })
    })

    test('an empty or missing title or subtitle is null', async () => {
      expect(await sent({ title: '', subtitle: '' })).toMatchObject({ title: null, subtitle: null })
      expect(await sent({})).toMatchObject({ title: null, subtitle: null, art_url: null })
    })

    test.each([
      ['http', 'http://images.example.com/a.jpg'],
      ['with a space', 'https://images.example.com/a b.jpg'],
      ['over 1000 characters', `https://images.example.com/${'a'.repeat(974)}`],
      ['empty', ''],
      ['https alone', 'https://'],
    ])('art that is %s is null: the play mustn\'t fail over it', async (_, art_url) => {
      expect((await sent({ title: 'Example', art_url })).art_url).toBeNull()
    })

    test('https art of 1000 characters is sent', async () => {
      const art_url = `https://images.example.com/${'a'.repeat(973)}`
      expect(art_url).toHaveLength(1000)
      expect((await sent({ title: 'Example', art_url })).art_url).toBe(art_url)
    })
  })

  test("tapBeat sends the tempo and when a beat fell, by the hub's clock", async () => {
    await api.tapBeat('RINCON_A1400', 120, 1800000042.5)
    const [path, init] = fetch.mock.calls[0]
    expect([path, init.method]).toEqual(['/api/groups/RINCON_A1400/beat', 'POST'])
    expect(JSON.parse(init.body)).toEqual({ bpm: 120, beat_epoch: 1800000042.5 })
  })

  test('a GET helper resolves to the reply', async () => {
    fetch.mockResolvedValue(json(200, [{ id: 'FV:2/3', title: 'Example', art_url: null }]))
    await expect(api.getFavorites()).resolves.toEqual([
      { id: 'FV:2/3', title: 'Example', art_url: null },
    ])
  })
})

describe('the group last controlled (focus)', () => {
  test.each([
    ['play', () => api.play('RINCON_A1400'), 'RINCON_A1400'],
    ['volume', () => api.setGroupVolume('RINCON_B1400', 30), 'RINCON_B1400'],
    ['the queue', () => api.removeFromQueue('PAT', 3), 'PAT'],
    ['a tapped beat', () => call('POST', '/api/groups/LR/beat', { bpm: 120 }), 'LR'],
    ['an escaped id', () => api.play('a/b c'), 'a/b c'],
  ])('a request to a group (%s) marks it', async (_, request, coord) => {
    await request()
    expect(focus.touched?.coord).toBe(coord)
  })

  test('marked when sent, even if it fails', async () => {
    fetch.mockRejectedValue(new TypeError('offline'))
    await api.pause('PAT').catch(() => {})
    expect(focus.touched?.coord).toBe('PAT')
  })

  test.each([
    ['a room', () => api.setRoomVolume('DEN', 10)],
    ['the party', () => api.party()],
    ['the state', () => api.getState()],
    ['Spotify', () => api.getSpotifyList('recent')],
    ['groups alone', () => call('GET', '/api/groups')],
  ])('a request that is not to one group (%s) marks none', async (_, request) => {
    await request()
    expect(focus.touched).toBe(null)
  })
})
