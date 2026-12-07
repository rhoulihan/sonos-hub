import { expect, test } from 'vitest'
import { groupCard, groupCards, groupTitle, roomsByName } from './groups.js'

const room = (uuid, name, online = true) => ({
  uuid,
  name,
  model: 'Play:3',
  ip: '192.168.1.20',
  volume: 20,
  muted: false,
  online,
  member_uuids: [uuid],
})
const group = (coordinator_uuid, room_uuids) => ({
  coordinator_uuid,
  room_uuids,
  transport: 'STOPPED',
  track: {},
  group_volume: 20,
})
const state = (rooms, groups) => ({
  rooms: Object.fromEntries(rooms.map((r) => [r.uuid, r])),
  groups,
})

const LR = room('LR', 'Living Room')
const DEN = room('DEN', 'Den')
const KIT = room('KIT', 'Kitchen')
const PAT = room('PAT', 'Patio')

test('no state yet: no cards', () => {
  expect(groupCards(null)).toEqual([])
})

test('one card per group, keyed by its coordinator and ordered by its name', () => {
  const s = state([LR, DEN, KIT, PAT], [group('PAT', ['PAT']), group('LR', ['LR', 'DEN', 'KIT'])])
  const cards = groupCards(s)
  expect(cards.map((c) => c.key)).toEqual(['LR', 'PAT'])
  expect(cards[0].group).toBe(s.groups[1])
})

test('the coordinator comes first, then the other rooms by name', () => {
  const s = state([DEN, KIT, PAT], [group('PAT', ['KIT', 'PAT', 'DEN'])])
  expect(groupCards(s)[0].rooms.map((r) => r.name)).toEqual(['Patio', 'Den', 'Kitchen'])
})

test('cards are ordered by the coordinator, not the first room by name', () => {
  // Den sorts first, but its group's coordinator is Patio: the card sorts as Patio.
  const s = state([LR, DEN, PAT], [group('PAT', ['PAT', 'DEN']), group('LR', ['LR'])])
  expect(groupCards(s).map((c) => c.key)).toEqual(['LR', 'PAT'])
})

test('a room no group lists still gets a card, with no group', () => {
  const gone = room('KIT', 'Kitchen', false)
  const cards = groupCards(state([LR, gone], [group('LR', ['LR'])]))
  expect(cards.map((c) => c.key)).toEqual(['KIT', 'LR'])
  expect(cards[0]).toEqual({ key: 'KIT', group: null, rooms: [gone] })
})

test('a uuid a group lists but the rooms do not is skipped', () => {
  const cards = groupCards(state([LR], [group('LR', ['LR', 'GHOST'])]))
  expect(cards[0].rooms).toEqual([LR])
})

test('roomsByName lists every room by name', () => {
  expect(roomsByName(state([PAT, LR, KIT, DEN], [])).map((r) => r.name)).toEqual([
    'Den',
    'Kitchen',
    'Living Room',
    'Patio',
  ])
  expect(roomsByName(null)).toEqual([])
})

test('groupCard finds the card of the group a room leads', () => {
  const home = state([LR, DEN, KIT, PAT], [group('LR', ['DEN', 'LR', 'KIT']), group('PAT', ['PAT'])])
  expect(groupCard(home, 'LR').rooms.map((r) => r.uuid)).toEqual(['LR', 'DEN', 'KIT'])
  expect(groupTitle(groupCard(home, 'LR'))).toBe('Living Room + Den + Kitchen')
  expect(groupTitle(groupCard(home, 'PAT'))).toBe('Patio')
})

test('groupCard is null for a room that leads no group, or an unknown id, or no state', () => {
  const home = state([LR, DEN, PAT], [group('LR', ['LR', 'DEN'])]) // Patio: offline, in no group
  expect(groupCard(home, 'DEN')).toBeNull() // a member, not the coordinator: a stale link
  expect(groupCard(home, 'PAT')).toBeNull()
  expect(groupCard(home, 'NOPE')).toBeNull()
  expect(groupCard(null, 'LR')).toBeNull()
})
