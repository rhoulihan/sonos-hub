<script>
  // A volume slider that moves at once under the finger: while it is dragged, and until its last
  // value has been sent, it shows its own value; after that the hub's state (`value`) wins.
  import { onDestroy } from 'svelte'
  import { createThrottle } from '../lib/throttle.svelte.js'

  // `icon`: a speaker before the slider; a room's row has its mute button instead.
  let { value, label, icon = true, disabled = false, onvolume, onerror } = $props()

  let dragging = $state(false)
  let local = $state(0)
  const sender = createThrottle(
    (volume) => onvolume(volume),
    150,
    (error) => onerror(error),
  )
  // Gone mid-drag (the room list closed, the card left): the last value still goes, silently.
  onDestroy(() => sender.dispose())
  const shown = $derived(dragging || sender.busy ? local : value)

  function input(event) {
    dragging = true
    local = Number(event.currentTarget.value)
    sender.push(local)
  }

  function release() {
    dragging = false
  }
</script>

<div class="volume">
  {#if icon}
    <svg class="icon" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
      <path fill="currentColor" d="M4 9h4l5-4v14l-5-4H4z" />
      <path fill="none" stroke="currentColor" stroke-width="2" d="M16 9a4 4 0 0 1 0 6" />
    </svg>
  {/if}
  <input
    class="range"
    type="range"
    min="0"
    max="100"
    step="1"
    value={shown}
    aria-label={label}
    {disabled}
    style="--fill: {shown}%"
    oninput={input}
    onchange={release}
    onpointerup={release}
    onpointercancel={release}
    onblur={release}
  />
  <span class="level" aria-hidden="true">{shown}</span>
</div>

<style>
  .volume {
    display: flex;
    align-items: center;
  }

  .icon {
    flex: none;
    margin-right: 8px;
    color: var(--muted);
  }

  .level {
    flex: none;
    width: 2.5em;
    margin-left: 8px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
    text-align: right;
  }

  /* The input is the 44 px touch target; its track is drawn thin inside it. */
  .range {
    flex: 1;
    min-width: 0;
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

  .range::-webkit-slider-runnable-track {
    height: 6px;
    border-radius: 3px;
    background: linear-gradient(
      to right,
      var(--accent) var(--fill),
      var(--track) var(--fill)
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
    background: var(--track);
  }

  .range::-moz-range-progress {
    height: 6px;
    border-radius: 3px;
    background: var(--accent);
  }

  .range::-moz-range-thumb {
    width: 20px;
    height: 20px;
    border: 2px solid var(--surface);
    border-radius: 50%;
    background: var(--accent);
  }
</style>
