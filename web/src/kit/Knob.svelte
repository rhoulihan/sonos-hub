<script>
  // A rotary knob: an SVG dial (eleven ticks from -135° to +135°, a coloured cap, a white pointer)
  // with `label` printed under it and the value, as `format` gives it, under that. 88 px wide;
  // the whole unit is the touch target. No outer margin.
  //
  // A slider (role, aria values, focusable). Drag up to turn it up, down to turn it down:
  // `sweepPx` (160) px of drag cover the whole range, whatever its size. Or keys: arrows a step
  // (up and right increase), PageUp/PageDown a tenth of the range, Home/End to min/max; with Alt,
  // Ctrl or Meta held they are left to the browser.
  //
  // `oninput(v)` on every change. `onchange(v)` once when a turn that changed it ends: on the
  // pointerup, pointercancel or lost pointer capture that ends a drag, a keyup, or the knob losing
  // focus. The caller throttles. `value` sets it, and a turn holds its own until `value` changes;
  // but a hub echo arriving mid-turn does change `value` and jolts the knob, so a caller holds its
  // own value (and passes it as `value`) from the first oninput until onchange.
  // `valuetext`, when given, is the value as a screen reader says it ('40 to the left'), if not as
  // `format` prints it ('L 40').
  // `cap`: 'grey' | 'blue' | 'green'.
  import { dragValue, keyValue, validStep } from './knob.js'

  let {
    value = $bindable(0),
    min = 0,
    max = 100,
    step = 1,
    label,
    cap = 'grey',
    format = (v) => String(v),
    valuetext = undefined,
    sweepPx = 160,
    oninput,
    onchange,
    disabled = false,
  } = $props()

  const uid = $props.id() // one per knob on the page, for its gradient's id
  const sheen = `${uid}-sheen`

  // Tick marks at radius 28 in to 25 (23 for the major ones, at the ends and the middle).
  const TICKS = Array.from({ length: 11 }, (_, i) => {
    const a = ((-135 + 27 * i) * Math.PI) / 180
    const inner = i % 5 === 0 ? 23 : 25
    const at = (r) => [round(32 + r * Math.sin(a)), round(32 - r * Math.cos(a))]
    const [x1, y1] = at(28)
    const [x2, y2] = at(inner)
    return { x1, y1, x2, y2, major: i % 5 === 0 }
  })

  function round(n) {
    return Math.round(n * 100) / 100
  }

  const angle = $derived(
    max > min ? -135 + (270 * Math.min(1, Math.max(0, (value - min) / (max - min)))) : -135,
  )

  // Drag px per step: `sweepPx` for the whole range. (min = max: Infinity, the knob can't move.)
  const pxPerStep = $derived((sweepPx * validStep(step)) / (max - min))

  let moved = false // changed since the last onchange
  let drag = null // { id, y, start } while a pointer holds the knob

  function set(next) {
    if (next === value) return
    value = next
    moved = true
    oninput?.(next)
  }

  function end() {
    if (!moved) return
    moved = false
    onchange?.(value)
  }

  function keydown(event) {
    if (disabled || event.altKey || event.ctrlKey || event.metaKey) return
    const next = keyValue(event.key, value, step, min, max)
    if (next === null) return
    event.preventDefault()
    set(next)
  }

  function keyup(event) {
    if (keyValue(event.key, value, step, min, max) !== null) end()
  }

  function pointerdown(event) {
    // One pointer at a time: a finger, a pen, or the main mouse button.
    if (disabled || drag || event.button !== 0) return
    drag = { id: event.pointerId, y: event.clientY, start: value }
    // The moves keep coming here when the finger leaves the knob.
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }

  function pointermove(event) {
    if (!drag || event.pointerId !== drag.id) return
    set(dragValue(drag.start, event.clientY - drag.y, step, min, max, pxPerStep))
  }

  /** The drag's pointer is up, cancelled, or no longer captured. */
  function release(event) {
    if (!drag || event.pointerId !== drag.id) return
    drag = null
    end()
  }
</script>

<div
  class="knob"
  class:disabled
  role="slider"
  tabindex={disabled ? -1 : 0}
  aria-label={label}
  aria-valuemin={min}
  aria-valuemax={max}
  aria-orientation="vertical"
  aria-valuenow={value}
  aria-valuetext={(valuetext ?? format)(value)}
  aria-disabled={disabled ? 'true' : undefined}
  onkeydown={keydown}
  onkeyup={keyup}
  onblur={end}
  onpointerdown={pointerdown}
  onpointermove={pointermove}
  onpointerup={release}
  onpointercancel={release}
  onlostpointercapture={release}
>
  <svg class="dial" width="64" height="64" viewBox="0 0 64 64" aria-hidden="true">
    <defs>
      <!-- Light from the top left on the --panel-1 body, darkening to the rim. -->
      <radialGradient id={sheen} cx="40%" cy="35%">
        <stop offset="0" stop-color="#fff" stop-opacity="0.22" />
        <stop offset="0.6" stop-color="#fff" stop-opacity="0" />
        <stop offset="0.6" stop-color="#000" stop-opacity="0" />
        <stop offset="1" stop-color="#000" stop-opacity="0.65" />
      </radialGradient>
    </defs>
    {#each TICKS as t}
      <line class="tick" class:major={t.major} x1={t.x1} y1={t.y1} x2={t.x2} y2={t.y2} />
    {/each}
    <circle class="drop" cx="32" cy="34" r="20" />
    <circle class="body" cx="32" cy="32" r="20" />
    <circle cx="32" cy="32" r="20" fill="url(#{sheen})" />
    <circle
      class="cap"
      class:blue={cap === 'blue'}
      class:green={cap === 'green'}
      cx="32"
      cy="32"
      r="9"
    />
    <line class="pointer" x1="32" y1="23" x2="32" y2="14" transform="rotate({angle} 32 32)" />
  </svg>
  <span class="name" aria-hidden="true">{label}</span>
  <span class="readout" aria-hidden="true">{format(value)}</span>
</div>

<style>
  .knob {
    display: inline-block;
    width: 88px;
    padding: 2px 0;
    border-radius: 4px;
    color: var(--text);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    text-align: center;
    vertical-align: top;
    cursor: ns-resize;
    touch-action: none;
    -webkit-user-select: none;
    user-select: none;
    -webkit-tap-highlight-color: transparent;
  }

  .knob.disabled {
    opacity: 0.4;
    cursor: default;
  }

  .dial {
    display: block;
    margin: 0 auto;
  }

  .tick {
    stroke: var(--text);
    stroke-opacity: 0.85;
    stroke-width: 1;
  }

  .tick.major {
    stroke-width: 2;
  }

  .drop {
    fill: #000;
    opacity: 0.5;
  }

  .body {
    fill: var(--panel-1);
    stroke: #000;
    stroke-width: 1.5;
  }

  .cap {
    fill: var(--metal-lo);
    opacity: 0.9;
  }

  .cap.blue {
    fill: var(--cap-blue);
  }

  .cap.green {
    fill: var(--cap-green);
  }

  .pointer {
    stroke: var(--metal-hi);
    stroke-width: 3;
    stroke-linecap: round;
  }

  .name {
    display: block;
    margin-top: 2px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.14em;
    line-height: 1.3;
    text-transform: uppercase;
  }

  .readout {
    display: block;
    color: var(--amber);
    font-size: 13px;
    line-height: 1.3;
  }
</style>
