/** Where a track is now, and where its beat is: the timing the spectrum bars lock to. */

/**
 * A group's track position in seconds now, or null when the hub sent none.
 * - While PLAYING it runs on from position_s: by the age of the reading when the hub sent it
 *   (sentAt − position_at, both hub epoch seconds; a missing sentAt counts as age 0), then by the
 *   time since this screen received it (nowMs − receivedAtMs, this screen's clock).
 * - Otherwise it stays at position_s.
 * - It is clamped to 0..duration_s. A missing duration, or 0 (as streams report), is no limit.
 * A time that is missing (or not a number) adds nothing, so the result is never NaN.
 */
export function trackPosition(group, sentAt, receivedAtMs, nowMs) {
  if (!Number.isFinite(group?.position_s)) return null
  let position = group.position_s
  if (group.transport === 'PLAYING') {
    if (Number.isFinite(sentAt) && Number.isFinite(group.position_at)) {
      position += sentAt - group.position_at
    }
    if (Number.isFinite(nowMs) && Number.isFinite(receivedAtMs)) {
      position += (nowMs - receivedAtMs) / 1000
    }
  }
  const end = group.duration_s > 0 ? group.duration_s : Infinity
  return Math.min(Math.max(position, 0), end)
}

/**
 * The beat's strength (0–1) at positionS: 1 on each beat, decaying as exp(−6 × the fraction of
 * the beat gone). Beats fall at phaseS (default 0) plus whole beats of 60 / bpm seconds, either
 * way. 0 without a tempo or a position.
 */
export function beatPulse(bpm, phaseS, positionS) {
  if (!(bpm > 0) || positionS == null) return 0
  const beats = ((positionS - (phaseS ?? 0)) * bpm) / 60
  const frac = ((beats % 1) + 1) % 1
  return Math.exp(-6 * frac)
}

/** How far back taps count, and how many it takes. */
const TAP_WINDOW_MS = 6000
const MIN_TAPS = 4

/**
 * The tempo of a run of taps (ms timestamps), or null:
 * - only the taps within 6 s of the newest count, and it takes at least 4;
 * - any interval more than 20 % off the median interval spoils the run;
 * - the span sets the tempo, the time from the first tap to the last over the intervals between
 *   them, so each tap's error counts once however many there are: bpm = 60000 / span, valid
 *   from 40 to 250.
 * lastTapMs is the newest tap, the moment a beat fell.
 */
export function tapTempo(tapsMs) {
  if (!Array.isArray(tapsMs) || tapsMs.length < MIN_TAPS) return null
  const sorted = [...tapsMs].sort((a, b) => a - b)
  const lastTapMs = sorted[sorted.length - 1]
  const recent = sorted.filter((t) => lastTapMs - t <= TAP_WINDOW_MS)
  if (recent.length < MIN_TAPS) return null
  const intervals = recent.slice(1).map((t, i) => t - recent[i])
  const median = middle(intervals)
  if (!(median > 0) || intervals.some((d) => Math.abs(d - median) > 0.2 * median)) return null
  const span = (lastTapMs - recent[0]) / intervals.length
  const bpm = 60000 / span
  return bpm >= 40 && bpm <= 250 ? { bpm, lastTapMs } : null
}

/** The median of a non-empty list of numbers. */
function middle(values) {
  const s = [...values].sort((a, b) => a - b)
  const m = Math.floor(s.length / 2)
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}

/**
 * The moment atMs (this screen's Date.now() clock) by the hub's clock, in epoch seconds: the
 * hub's time when it sent the state (sentAt) plus the time since this screen received it. Without
 * sentAt the group's reading time (positionAt) stands in, as trackPosition counts a missing
 * sentAt as age 0. null without either, or without the receipt time or the moment.
 */
export function hubTime(sentAt, positionAt, receivedAtMs, atMs) {
  const sent = Number.isFinite(sentAt) ? sentAt : positionAt
  if (![sent, receivedAtMs, atMs].every(Number.isFinite)) return null
  return sent + (atMs - receivedAtMs) / 1000
}

/** How near now an event's time must be to be believed. */
const NEAR_MS = 10000

/**
 * When a tap happened (epoch ms): timeOrigin + the event's timeStamp, the moment of the touch
 * even if the page was busy before its handler ran; else nowMs, when that sum is no time within
 * 10 s of now (no stamp, no origin, or a stamp on another clock).
 */
export function tapTimeMs(timeStamp, timeOrigin, nowMs) {
  const at = timeOrigin + timeStamp
  return Number.isFinite(at) && Math.abs(at - nowMs) <= NEAR_MS ? at : nowMs
}
