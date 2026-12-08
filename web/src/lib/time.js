/**
 * Times and counts as text. A leaf: it imports nothing, so the dot screens (dots/frames.js) use it
 * without pulling in the API and its stores. format.js offers the same functions.
 */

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
