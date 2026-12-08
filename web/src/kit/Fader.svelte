<script>
  // A slide fader: a native <input type="range"> (keyboard, touch and screen readers come with it)
  // drawn as a black slot with a silver cap. It fills its container's width; the input is 44 px
  // tall, the touch target, with the slot thin inside it. No outer margin.
  //
  // `label` is its aria-label. `oninput(v)` on every move; `onchange(v)` once when a move ends:
  // on the native change, or on pointerup, pointercancel or blur, whichever comes first (a drag
  // that ends where it began fires no native change, and a caller waiting for the end would wait
  // for ever). The caller throttles. `value` sets the position, and a move holds its own until
  // `value` changes; but a hub echo arriving mid-move does change `value` and jumps the cap under
  // the finger, so a caller holds its own value (and passes it as `value`) from the first oninput
  // until onchange, as VolumeSlider does.
  //
  // On a touch screen only the cap moves it: a touch that lands off the cap (more than a finger,
  // 22 px, either side of its centre) moves nothing until it lifts, so a tap on the slot jumps no
  // volume and a swipe that starts there doesn't drag it. The browser still moves the native cap
  // to the finger, as `input`: that is put back at once, before it is drawn, and not passed on. A
  // mouse or a pen may click anywhere on the slot, as before; the keyboard is unchanged.
  let {
    value,
    min = 0,
    max = 100,
    step = 1,
    label,
    oninput,
    onchange,
    disabled = false,
  } = $props()

  const CAP = 22 // the cap's width in px, as drawn below
  const REACH = 22 // how far from the cap's centre a finger may land and hold it: 44 px across

  let moved = false // an input since the last onchange
  let offCap = false // a touch under way that landed off the cap: it moves nothing

  /** A press: a touch is judged by where it lands; anything else may move it. */
  function down(event) {
    offCap = event.pointerType === 'touch' && !onCap(event.currentTarget, event.clientX)
  }

  /** Whether `x` is within a finger of the cap's centre (the value still the one before). */
  function onCap(range, x) {
    const box = range.getBoundingClientRect()
    const span = Number(range.max) - Number(range.min)
    const along = span > 0 ? (Number(range.value) - Number(range.min)) / span : 0
    const centre = box.left + CAP / 2 + along * (box.width - CAP)
    return Math.abs(x - centre) <= REACH
  }

  function input(event) {
    if (offCap) {
      event.currentTarget.value = String(value) // back where it was, before it is drawn
      return
    }
    moved = true
    oninput?.(Number(event.currentTarget.value))
  }

  /** A press lifted or cancelled: the next is judged afresh. */
  function lift(event) {
    if (offCap) offCap = false
    else end(event)
  }

  function end(event) {
    if (!moved) return
    moved = false
    onchange?.(Number(event.currentTarget.value))
  }
</script>

<!-- min, max and step before value: set the other way round, a value outside 0..100 is clamped. -->
<input
  class="fader"
  type="range"
  {min}
  {max}
  {step}
  {value}
  aria-label={label}
  {disabled}
  oninput={input}
  onchange={end}
  onpointerdown={down}
  onpointerup={lift}
  onpointercancel={lift}
  onblur={end}
/>

<style>
  .fader {
    display: block;
    width: 100%;
    height: 44px;
    margin: 0;
    padding: 0;
    background: transparent;
    -webkit-appearance: none;
    appearance: none;
    cursor: pointer;
  }

  .fader:disabled {
    opacity: 0.4;
    cursor: default;
  }

  /* The slot: 4 px of black with a lit lower lip. */
  .fader::-webkit-slider-runnable-track {
    height: 4px;
    border-radius: 2px;
    background: #000;
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.1);
  }

  /* The cap: brushed metal, lightest left of centre, with a dark centre line (the first layer,
     2 × 20 px). margin-top centres it on the slot: (4 - 24) / 2. */
  /* (22 px wide: CAP, in the script.) */
  .fader::-webkit-slider-thumb {
    width: 22px;
    height: 24px;
    margin-top: -10px;
    border: 0;
    border-radius: 2px;
    background:
      linear-gradient(rgba(0, 0, 0, 0.85), rgba(0, 0, 0, 0.85)) center / 2px 20px no-repeat,
      linear-gradient(90deg, var(--metal-lo), var(--metal-hi) 45%, var(--metal-lo));
    box-shadow: 0 2px 3px #000;
    -webkit-appearance: none;
    appearance: none;
  }

  .fader::-moz-range-track {
    height: 4px;
    border-radius: 2px;
    background: #000;
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.1);
  }

  .fader::-moz-range-thumb {
    width: 22px;
    height: 24px;
    border: 0;
    border-radius: 2px;
    background:
      linear-gradient(rgba(0, 0, 0, 0.85), rgba(0, 0, 0, 0.85)) center / 2px 20px no-repeat,
      linear-gradient(90deg, var(--metal-lo), var(--metal-hi) 45%, var(--metal-lo));
    box-shadow: 0 2px 3px #000;
  }
</style>
