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

  let moved = false // an input since the last onchange

  function input(event) {
    moved = true
    oninput?.(Number(event.currentTarget.value))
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
  onpointerup={end}
  onpointercancel={end}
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
