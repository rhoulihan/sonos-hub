<script>
  // A labelled slider for a speaker setting (bass, treble, balance, a level). Like VolumeSlider it
  // moves at once under the finger and sends through a throttle (150 ms, the last value always
  // sent); while it is dragged, and until its last value has gone, it shows its own value.
  //
  // `centre`: the fill runs from the middle, which is marked. `detent`: dragged to within that of
  // 0, it stops at 0 (arrow keys step past it, one at a time). `text` is the value as shown beside
  // the label, `valuetext` as a screen reader says it (if not the number).
  import { onDestroy, untrack } from 'svelte'
  import { createThrottle } from '../lib/throttle.svelte.js'

  let {
    id,
    label,
    value,
    min,
    max,
    step = 1,
    centre = false,
    detent = 0,
    text = String,
    valuetext = undefined,
    disabled = false,
    onvalue,
    onerror = () => {},
  } = $props()

  // The sender given when the slider was made: a value still waiting when the slider goes (its
  // sheet now shows another room) goes where it was meant to.
  const send = untrack(() => onvalue)
  const sender = createThrottle(
    (next) => send(next),
    150,
    (error) => onerror(error),
  )
  onDestroy(() => sender.dispose())

  let dragging = $state(false)
  let pointer = false // a finger or a mouse holds it: the detent applies
  let local = $state(0)
  const shown = $derived(dragging || sender.busy ? local : value)
  const at = $derived(((shown - min) / (max - min)) * 100)

  function input(event) {
    const range = event.currentTarget
    let next = Number(range.value)
    if (pointer && next !== 0 && Math.abs(next) <= detent) {
      next = 0
      range.value = '0'
    }
    dragging = true
    local = next
    sender.push(next)
  }

  function release() {
    dragging = false
    pointer = false
  }
</script>

<div class="setting">
  <div class="top">
    <label class="label" for={id}>{label}</label>
    <span class="value" aria-hidden="true">{text(shown)}</span>
  </div>
  <input
    class="range"
    class:centre
    {id}
    type="range"
    {min}
    {max}
    {step}
    value={shown}
    aria-valuetext={valuetext?.(shown)}
    {disabled}
    style="--from: {centre ? Math.min(at, 50) : 0}%; --to: {centre ? Math.max(at, 50) : at}%"
    oninput={input}
    onpointerdown={() => (pointer = true)}
    onchange={release}
    onpointerup={release}
    onpointercancel={release}
    onblur={release}
  />
</div>

<style>
  .setting {
    margin-bottom: 4px;
  }

  .top {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
  }

  .label {
    font-weight: 500;
  }

  .value {
    margin-left: 8px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  /* The input is the 44 px touch target; its track is drawn thin inside it. */
  .range {
    display: block;
    width: 100%;
    height: 44px;
    margin: 0;
    background: transparent;
    -webkit-appearance: none;
    appearance: none;
    cursor: pointer;
  }

  .range:disabled {
    cursor: default;
    opacity: 0.5;
  }

  /* The fill, from --from to --to; a centred slider also marks its middle. */
  .range::-webkit-slider-runnable-track {
    height: 6px;
    border-radius: 3px;
    background: linear-gradient(
      to right,
      var(--track) var(--from),
      var(--accent) var(--from),
      var(--accent) var(--to),
      var(--track) var(--to)
    );
  }

  .range.centre::-webkit-slider-runnable-track {
    background:
      linear-gradient(
        to right,
        transparent calc(50% - 1px),
        var(--text) calc(50% - 1px),
        var(--text) calc(50% + 1px),
        transparent calc(50% + 1px)
      ),
      linear-gradient(
        to right,
        var(--track) var(--from),
        var(--accent) var(--from),
        var(--accent) var(--to),
        var(--track) var(--to)
      );
  }

  .range::-webkit-slider-thumb {
    width: 24px;
    height: 24px;
    margin-top: -9px;
    border: 2px solid var(--surface);
    border-radius: 50%;
    background: var(--accent);
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3);
    -webkit-appearance: none;
    appearance: none;
  }

  .range::-moz-range-track {
    height: 6px;
    border-radius: 3px;
    background: linear-gradient(
      to right,
      var(--track) var(--from),
      var(--accent) var(--from),
      var(--accent) var(--to),
      var(--track) var(--to)
    );
  }

  .range::-moz-range-thumb {
    width: 20px;
    height: 20px;
    border: 2px solid var(--surface);
    border-radius: 50%;
    background: var(--accent);
  }
</style>
