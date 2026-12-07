const byName = (a, b) => a.name.localeCompare(b.name)

/**
 * The Rooms view's cards from a SystemState: one per group, keyed by its coordinator, and one per
 * room no group lists (a speaker that went offline and left the topology), with `group: null`.
 * A card's `rooms` put the coordinator first, then the others by name; cards are ordered by the
 * name of their first room.
 */
export function groupCards(state) {
  if (!state) return []
  const grouped = new Set()
  const cards = state.groups.map((group) => {
    const lead = (room) => (room.uuid === group.coordinator_uuid ? 0 : 1)
    const rooms = group.room_uuids
      .map((uuid) => state.rooms[uuid])
      .filter(Boolean)
      .sort((a, b) => lead(a) - lead(b) || byName(a, b))
    for (const room of rooms) grouped.add(room.uuid)
    return { key: group.coordinator_uuid, group, rooms }
  })
  for (const room of Object.values(state.rooms)) {
    if (!grouped.has(room.uuid)) cards.push({ key: room.uuid, group: null, rooms: [room] })
  }
  return cards.filter((card) => card.rooms.length).sort((a, b) => byName(a.rooms[0], b.rooms[0]))
}

/** Every room, by name. */
export function roomsByName(state) {
  return Object.values(state?.rooms ?? {}).sort(byName)
}

/** The card of the group `coord` leads, or null when it leads none (e.g. a stale link). */
export function groupCard(state, coord) {
  return groupCards(state).find((card) => card.group && card.key === coord) ?? null
}

/** A card's title: its rooms' names, the coordinator first. */
export const groupTitle = (card) => card.rooms.map((room) => room.name).join(' + ')
