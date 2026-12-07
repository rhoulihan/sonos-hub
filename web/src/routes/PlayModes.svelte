<script>
  // A group card's play modes: shuffle, repeat (off, all, one), crossfade, and the sleep timer.
  // Like play and mute, each shows what a tap asked for at once, while its request is in flight;
  // once the last one settles, the hub's state wins. A stream has no shuffle or repeat, and a
  // mode the hub couldn't read (null) can't be changed from here.
  //
  // The time left on the sleep timer is the hub's reading of it, counted down here between
  // readings: each new reading, or a tap, starts the count again.
  import * as api from '../lib/api.js'
  import { sleepLeft } from '../lib/format.js'

  // `disabled`: the group's coordinator is offline (they all go to it).
  let { coord, group, disabled = false, onerror } = $props()

  const LENGTHS = [15, 30, 45, 60, 90] // minutes
  const NEXT_REPEAT = { off: 'all', all: 'one', one: 'off' }

  let intended = $state({}) // 'mode' ({shuffle, repeat}), 'crossfade' or 'sleep' (s) -> asked for
  const inFlight = {} // the same keys -> the latest request
  const shuffle = $derived(intended.mode?.shuffle ?? group.shuffle)
  const repeat = $derived(intended.mode?.repeat ?? group.repeat)
  const crossfade = $derived(intended.crossfade ?? group.crossfade)
  const radio = $derived(Boolean(group.track?.station))
  // Shuffle and repeat are one reading, and one setting.
  const modeFixed = $derived(disabled || radio || group.shuffle === null || group.repeat === null)

  let choosing = $state(false) // the sleep timer's lengths are shown
  let sleepButton = $state()
  let deadline = $state(null) // when the sleep timer runs out, by Date.now(); null: none
  let now = $state(0)
  const left = $derived(deadline === null ? 0 : Math.ceil((deadline - now) / 1000)) // seconds

  $effect(() => {
    const seconds = 'sleep' in intended ? intended.sleep : group.sleep_remaining_s
    const at = Date.now() // not `now`: reading it here would start the count again at each tick
    now = at
    deadline = seconds == null ? null : at + seconds * 1000
  })

  $effect(() => {
    if (deadline === null) return
    const tick = setInterval(() => {
      now = Date.now()
      if (now >= deadline) deadline = null // run out: the speakers stop
    }, 1000)
    return () => clearInterval(tick)
  })

  function optimistic(key, value, request) {
    intended[key] = value
    inFlight[key] = request
    request.catch(onerror).finally(() => {
      if (inFlight[key] !== request) return // a later tap's request is still in flight
      delete inFlight[key]
      delete intended[key]
    })
  }

  function setMode(change) {
    const mode = { shuffle, repeat, ...change }
    optimistic('mode', mode, api.setPlayMode(coord, mode.shuffle, mode.repeat))
  }

  function toggleCrossfade() {
    optimistic('crossfade', !crossfade, api.setCrossfade(coord, !crossfade))
  }

  function sleep(minutes) {
    choosing = false
    sleepButton.focus() // the choice it was on has gone
    optimistic('sleep', minutes === null ? null : minutes * 60, api.setSleepTimer(coord, minutes))
  }
</script>

<div class="modes">
  <button
    class="mode"
    type="button"
    aria-label="Shuffle"
    aria-pressed={shuffle === true}
    disabled={modeFixed}
    onclick={() => setMode({ shuffle: !shuffle })}
  >
    <svg class="glyph" viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
      <path
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        d="M3 7h3.5l9 10H20M3 17h3.5l9-10H20M17 4l3 3-3 3M17 14l3 3-3 3"
      />
    </svg>
  </button>
  <button
    class="mode"
    class:on={repeat === 'all' || repeat === 'one'}
    type="button"
    aria-label={repeat ? `Repeat ${repeat}` : 'Repeat'}
    disabled={modeFixed}
    onclick={() => setMode({ repeat: NEXT_REPEAT[repeat] })}
  >
    <svg class="glyph" viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
      <path
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        d="M4 12V9a2 2 0 0 1 2-2h13M16 4l3 3-3 3M20 12v3a2 2 0 0 1-2 2H5M8 20l-3-3 3-3"
      />
      {#if repeat === 'one'}
        <text x="12" y="15" fill="currentColor" font-size="8" font-weight="700" text-anchor="middle">
          1
        </text>
      {/if}
    </svg>
  </button>
  <button
    class="mode"
    type="button"
    aria-label="Crossfade"
    aria-pressed={crossfade === true}
    disabled={disabled || group.crossfade === null}
    onclick={toggleCrossfade}
  >
    <!-- Two tracks blending: the end of one overlaps the start of the next. -->
    <svg class="glyph" viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
      <circle cx="9" cy="12" r="6" fill="none" stroke="currentColor" stroke-width="2" />
      <circle cx="15" cy="12" r="6" fill="none" stroke="currentColor" stroke-width="2" />
    </svg>
  </button>
  <button
    class="mode"
    class:on={left > 0}
    type="button"
    aria-label={left > 0 ? `Sleep timer, ${sleepLeft(left)} left` : 'Sleep timer'}
    aria-expanded={choosing && !disabled}
    {disabled}
    bind:this={sleepButton}
    onclick={() => (choosing = !choosing)}
  >
    <svg class="glyph inline" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
      <path fill="currentColor" d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z" />
    </svg>
    <span class="time">{left > 0 ? sleepLeft(left) : 'Sleep'}</span>
  </button>
</div>

{#if choosing && !disabled}
  <div class="lengths" role="group" aria-label="Sleep after">
    {#each LENGTHS as minutes (minutes)}
      <button class="length" type="button" onclick={() => sleep(minutes)}>{minutes} min</button>
    {/each}
    {#if left > 0}
      <button class="length" type="button" aria-label="Turn off timer" onclick={() => sleep(null)}>
        Turn off
      </button>
    {/if}
  </div>
{/if}

<style>
  .modes,
  .lengths {
    display: grid;
    grid-gap: 8px;
    margin: 8px 0 4px;
  }

  .modes {
    /* The sleep timer's button is wider: it says the time left. */
    grid-template-columns: repeat(3, minmax(0, 1fr)) minmax(0, 1.5fr);
  }

  .lengths {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .mode,
  .length {
    display: block;
    height: 44px;
    padding: 0 4px;
    overflow: hidden;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: transparent;
    color: var(--text);
    font-size: 0.95rem;
    font-weight: 500;
    line-height: 42px;
    text-align: center;
    white-space: nowrap;
    cursor: pointer;
  }

  .mode:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .mode[aria-pressed='true'],
  .mode.on {
    border-color: var(--accent);
    color: var(--accent);
  }

  .mode[aria-expanded='true'] {
    background: var(--border);
  }

  .glyph {
    display: block;
    margin: 9px auto 0;
  }

  .glyph.inline {
    display: inline-block;
    margin: 0 4px 0 0;
    vertical-align: middle;
  }

  .time {
    vertical-align: middle;
  }

  @media (max-width: 379px) {
    .glyph.inline {
      display: none; /* the time left needs the room */
    }
  }
</style>
