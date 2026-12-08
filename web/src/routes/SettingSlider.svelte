<script>
  // A speaker setting (bass, balance, a level) as a knob or a fader. It turns at once under the
  // finger and sends through a throttle (150 ms, the last value always sent); from the first turn
  // until its last value has gone, it shows its own value, so a reply arriving meanwhile doesn't
  // jolt it. Each turn shows on the display as `readout` (PATIO · BASS) with the value, for 1.5 s.
  //
  // `kind`: 'knob' (with `cap`, its label and value printed under it) or 'fader' (its label and
  // value in a line above it). `detent`: turned by a finger to within that of 0, it stops at 0
  // (arrow keys step past it, one at a time). `text` is the value as shown, `valuetext` as a
  // screen reader says it (if not as shown).
  import { onDestroy, untrack } from 'svelte'
  import Fader from '../kit/Fader.svelte'
  import Knob from '../kit/Knob.svelte'
  import { display } from '../lib/display.svelte.js'
  import { createThrottle } from '../lib/throttle.svelte.js'

  let {
    kind = 'knob',
    label,
    readout,
    value,
    min,
    max,
    step = 1,
    cap = 'grey',
    detent = 0,
    text = String,
    valuetext = undefined,
    disabled = false,
    onvalue,
    onerror = () => {},
  } = $props()

  // The sender given when the control was made: a value still waiting when it goes (its sheet now
  // shows another room) goes where it was meant to.
  const send = untrack(() => onvalue)
  const sender = createThrottle(
    (next) => send(next),
    150,
    (error) => onerror(error),
  )
  onDestroy(() => sender.dispose())

  let turning = $state(false)
  let pointer = false // a finger or a mouse holds it: the detent applies
  let local = $state(0)
  const shown = $derived(turning || sender.busy ? local : value)

  function input(next) {
    if (pointer && next !== 0 && Math.abs(next) <= detent) next = 0
    turning = true
    local = next
    sender.push(next)
    display.showValue({ label: readout, value: next, min, max, text: text(next) })
  }

  /** A turn has ended (let go, blurred, a key let up): no finger holds it now either. */
  function end() {
    turning = false
    pointer = false
  }
</script>

{#if kind === 'knob'}
  <!-- The knob's own value is ours (bound): a detent puts it back to 0 under the finger. A key
       is no finger: pressed (seen before the knob turns), it ends any press whose release was
       lost. -->
  <span
    class="knob-box"
    role="none"
    onpointerdown={() => (pointer = true)}
    onpointerup={() => (pointer = false)}
    onpointercancel={() => (pointer = false)}
    onlostpointercapture={() => (pointer = false)}
    onkeydowncapture={() => (pointer = false)}
  >
    <Knob
      bind:value={() => shown, (v) => (local = v)}
      {min}
      {max}
      {step}
      {label}
      {cap}
      format={text}
      {valuetext}
      {disabled}
      oninput={input}
      onchange={end}
    />
  </span>
{:else}
  <div class="setting">
    <div class="top" aria-hidden="true">
      <span class="name">{label}</span>
      <span class="value">{text(shown)}</span>
    </div>
    <Fader value={shown} {min} {max} {step} {label} {disabled} oninput={input} onchange={end} />
  </div>
{/if}

<style>
  .knob-box {
    display: inline-block;
    vertical-align: top;
  }

  .top {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    margin: 0 2px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    text-transform: uppercase;
  }

  .name {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.14em;
  }

  .value {
    margin-left: 8px;
    color: var(--amber);
    font-size: 13px;
    font-weight: 600;
  }
</style>
