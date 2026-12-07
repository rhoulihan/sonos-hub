/**
 * For component tests: the placeholder home as the hub sends it. Living Room + Den + Kitchen
 * (led by Living Room), and Patio alone. Each room, the two groups and their tracks can be
 * overridden by key: `home({ rooms: { DEN: { muted: true } }, patio: { transport: 'PLAYING' } })`.
 */
export const room = (uuid, name, extra = {}) => ({
  uuid,
  name,
  model: 'Play:3',
  ip: '192.168.1.21',
  volume: 20,
  muted: false,
  online: true,
  member_uuids: [uuid],
  stereo_pair: false,
  ...extra,
})

export const track = (extra = {}) => ({
  title: null,
  artist: null,
  album: null,
  art_url: null,
  uri: null,
  station: null,
  ...extra,
})

export const group = (coordinator_uuid, room_uuids, extra = {}) => ({
  coordinator_uuid,
  room_uuids,
  transport: 'STOPPED',
  track: track(),
  group_volume: 20,
  shuffle: false,
  repeat: 'off',
  crossfade: false,
  sleep_remaining_s: null,
  ...extra,
})

export function home({ rooms = {}, living = {}, patio = {} } = {}) {
  const all = [
    room('LR', 'Living Room', rooms.LR),
    room('DEN', 'Den', rooms.DEN),
    room('KIT', 'Kitchen', rooms.KIT),
    room('PAT', 'Patio', rooms.PAT),
  ]
  return {
    rooms: Object.fromEntries(all.map((r) => [r.uuid, r])),
    groups: [group('PAT', ['PAT'], patio), group('LR', ['LR', 'DEN', 'KIT'], living)],
  }
}

/** A promise the test settles: `const d = deferred(); api.x.mockReturnValue(d.promise)`. */
export function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}
