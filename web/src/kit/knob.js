// The knob's arithmetic, kept pure so it is tested without a DOM. Every result is a value the knob
// can hold: on the `step` grid counted from `min`, and inside min..max. A step that isn't a
// positive number (0, negative, NaN, missing) counts as 1 instead of making the result NaN.

/** `step` if it is a positive number, else 1. */
export function validStep(step) {
  return step > 0 ? step : 1
}

/** `v` rounded to the nearest step from `min`, then clamped to min..max. */
export function snap(v, step, min, max) {
  step = validStep(step)
  const steps = Math.round((v - min) / step)
  // toFixed drops the binary noise of decimal steps (0.1 + 0.2).
  const snapped = Number((min + steps * step).toFixed(decimals(step)))
  return Math.min(max, Math.max(min, snapped))
}

/**
 * The value after a vertical drag of `dy` px (screen y: negative is up) from `start`: one step per
 * `pxPerStep` px, up increases.
 */
export function dragValue(start, dy, step, min, max, pxPerStep = 6) {
  step = validStep(step)
  return snap(start + Math.round(-dy / pxPerStep) * step, step, min, max)
}

/**
 * The value after `key` (a KeyboardEvent.key) from `value`, or null if the knob doesn't use that
 * key. Arrows move a step (up and right increase); PageUp and PageDown a tenth of the range, at
 * least a step; Home and End go to min and max.
 */
export function keyValue(key, value, step, min, max) {
  step = validStep(step)
  const page = Math.max(step, (max - min) / 10)
  const by = (delta) => snap(value + delta, step, min, max)
  switch (key) {
    case 'ArrowUp':
    case 'ArrowRight':
      return by(step)
    case 'ArrowDown':
    case 'ArrowLeft':
      return by(-step)
    case 'PageUp':
      return by(page)
    case 'PageDown':
      return by(-page)
    case 'Home':
      return min
    case 'End':
      return max
    default:
      return null
  }
}

function decimals(n) {
  const text = String(n)
  const dot = text.indexOf('.')
  return dot < 0 ? 0 : text.length - dot - 1
}
