/** Sonos alarms, as words for the UI, and the alarm form's choice of what one plays. */

/** The days of the week as the hub names them, Monday first. */
export const WEEK = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU']
export const DAY_NAMES = {
  MO: 'Mon',
  TU: 'Tue',
  WE: 'Wed',
  TH: 'Thu',
  FR: 'Fri',
  SA: 'Sat',
  SU: 'Sun',
}
export const WEEKDAYS = WEEK.slice(0, 5)
export const WEEKENDS = WEEK.slice(5)

const same = (days, other) => days.length === other.length && other.every((d) => days.includes(d))

/** When an alarm goes off, by its days (in WEEK's order): "Weekdays", "Mon, Wed", "Once"... */
export function daysText(days) {
  if (same(days, WEEK)) return 'Every day'
  if (same(days, WEEKDAYS)) return 'Weekdays'
  if (same(days, WEEKENDS)) return 'Weekends'
  if (days.length === 0) return 'Once'
  return days.map((day) => DAY_NAMES[day]).join(', ')
}

/** How long an alarm plays: its duration ('HH:MM', or null) as "15 min", "1 hour", "1 h 30 min". */
export function durationText(duration) {
  if (duration === null) return 'Until stopped'
  const [hours, minutes] = duration.split(':').map(Number)
  if (!hours) return `${minutes} min`
  if (!minutes) return `${hours} hour${hours === 1 ? '' : 's'}`
  return `${hours} h ${minutes} min`
}

/** What an alarm plays, in words: its title, or what its kind is. */
export function sourceText(source) {
  if (source.kind === 'chime') return 'Sonos Chime'
  if (source.kind === 'queue') return "The room's queue"
  return source.title || 'Set in the Sonos app'
}

/** An alarm's source as the form's choice: 'chime', 'queue', 'other', 'favorite:<id>' or
 * 'station:<id>'. */
export function sourceValue(source) {
  return source.kind === 'favorite' || source.kind === 'station'
    ? `${source.kind}:${source.id}`
    : source.kind
}

/** The form's choice as the source the hub takes. */
export function sourceBody(value) {
  const colon = value.indexOf(':')
  if (colon < 0) return { kind: value }
  const kind = value.slice(0, colon)
  const id = value.slice(colon + 1)
  return { kind, id: kind === 'station' ? Number(id) : id }
}
