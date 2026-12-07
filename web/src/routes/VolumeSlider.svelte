<script>
  // A volume fader that moves at once under the finger: while it is dragged, and until its last
  // value has been sent, it shows its own value; after that the hub's state (`value`) wins. The
  // LED ladder above it and the level beside that show the same value: the setting, not a meter.
  // `ladder`: false for a mini fader (a room in the group sheet), the level beside the fader.
  // `onstart()` (optional) as a move starts, before its first value goes.
  import { onDestroy } from 'svelte'
  import Fader from '../kit/Fader.svelte'
  import LedLadder from '../kit/LedLadder.svelte'
  import { createThrottle } from '../lib/throttle.svelte.js'

  let { value, label, ladder = true, disabled = false, onvolume, onerror, onstart } = $props()

  let dragging = $state(false)
  let local = $state(0)
  const sender = createThrottle(
    (volume) => onvolume(volume),
    150,
    (error) => onerror(error),
  )
  // Gone mid-drag (a room left the group, the strip went): the last value still goes, silently.
  onDestroy(() => sender.dispose())
  const shown = $derived(dragging || sender.busy ? local : value)

  function input(volume) {
    if (!dragging) onstart?.()
    dragging = true
    local = volume
    sender.push(local)
  }

  function release() {
    dragging = false
  }
</script>

{#if ladder}
  <div class="meter" class:off={disabled}>
    <div class="bar"><LedLadder value={shown} /></div>
    <span class="level" aria-hidden="true">{shown}</span>
  </div>
  <Fader value={shown} {label} {disabled} oninput={input} onchange={release} />
{:else}
  <div class="mini">
    <div class="bar"><Fader value={shown} {label} {disabled} oninput={input} onchange={release} /></div>
    <span class="level" class:off={disabled} aria-hidden="true">{shown}</span>
  </div>
{/if}

<style>
  .meter,
  .mini {
    display: flex;
    align-items: center;
  }

  .meter.off {
    opacity: 0.4;
  }

  .bar {
    flex: 1;
    min-width: 0;
  }

  /* The level, in the display's amber: a lit value. */
  .level {
    flex: none;
    width: 2.2em;
    margin-left: 8px;
    color: var(--amber);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 16px;
    font-variant-numeric: tabular-nums;
    font-weight: 600;
    line-height: 1;
    text-align: right;
  }

  .level.off {
    opacity: 0.4;
  }
</style>
