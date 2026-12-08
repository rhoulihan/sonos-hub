<script>
  // A channel strip's play modes, as keys with LEDs: SHUF (shuffle), RPT (repeat: off, all with
  // its LED green, one with it amber and the legend RPT 1), XFADE (crossfade) and SLEEP (the sleep
  // timer; it says the time left). Like play and mute, each shows what a tap asked for at once,
  // while its request is in flight; once the last one settles, the hub's state wins. A stream has
  // no shuffle or repeat, and a mode the hub couldn't read (null) can't be changed from here.
  //
  // The time left on the sleep timer is the hub's reading of it, counted down here between
  // readings: each new reading, or a tap, starts the count again. With ICON KEYS each key shows
  // its symbol (RPT 1 its own), but SLEEP still says the time left while the timer runs: data.
  import Key from '../kit/Key.svelte'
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
  let sleepKey // the SLEEP key's button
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
    sleepKey.focus() // the choice it was on has gone
    optimistic('sleep', minutes === null ? null : minutes * 60, api.setSleepTimer(coord, minutes))
  }

  // An attachment: keeps the SLEEP key's button.
  const keepSleepKey = (node) => {
    sleepKey = node
  }
</script>

<div class="modes">
  <Key
    size="sm"
    led="green"
    lit={shuffle === true}
    label="Shuffle"
    pressed={shuffle === true}
    icon="shuffle"
    disabled={modeFixed}
    onclick={() => setMode({ shuffle: !shuffle })}>Shuf</Key
  >
  <Key
    size="sm"
    led={repeat === 'one' ? 'amber' : 'green'}
    lit={repeat === 'all' || repeat === 'one'}
    label={repeat ? `Repeat ${repeat}` : 'Repeat'}
    icon={repeat === 'one' ? 'repeat-one' : 'repeat'}
    disabled={modeFixed}
    onclick={() => setMode({ repeat: NEXT_REPEAT[repeat] })}>{repeat === 'one' ? 'Rpt 1' : 'Rpt'}</Key
  >
  <Key
    size="sm"
    led="green"
    lit={crossfade === true}
    label="Crossfade"
    pressed={crossfade === true}
    icon="crossfade"
    disabled={disabled || group.crossfade === null}
    onclick={toggleCrossfade}>Xfade</Key
  >
  <Key
    size="sm"
    led="amber"
    lit={left > 0}
    label={left > 0 ? `Sleep timer, ${sleepLeft(left)} left` : 'Sleep timer'}
    aria-expanded={choosing && !disabled}
    icon={left > 0 ? undefined : 'sleep'}
    {disabled}
    {@attach keepSleepKey}
    onclick={() => (choosing = !choosing)}>{left > 0 ? sleepLeft(left) : 'Sleep'}</Key
  >
</div>

{#if choosing && !disabled}
  <div class="lengths" role="group" aria-label="Sleep after">
    {#each LENGTHS as minutes (minutes)}
      <Key size="sm" onclick={() => sleep(minutes)}>{minutes} min</Key>
    {/each}
    {#if left > 0}
      <Key size="sm" label="Turn off timer" icon="power" onclick={() => sleep(null)}>
        Turn off
      </Key>
    {/if}
  </div>
{/if}

<style>
  .modes,
  .lengths {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    grid-gap: 6px;
  }

  .lengths {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    margin-top: 6px;
  }
</style>
