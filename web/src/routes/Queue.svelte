<script>
  // The queue of the group `coord` leads: play from a track, move it, remove it, or clear it all.
  // The queue is not in the live state, so it is read again after every change, and whenever the
  // group's track changes (the Sonos app, or the queue playing on, may have changed it). Changes
  // go one at a time, since each may shift the indexes the next one names.
  import { onMount, tick } from 'svelte'
  import * as api from '../lib/api.js'
  import { errorText, plural } from '../lib/format.js'
  import { groupTitle } from '../lib/groups.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Art from './Art.svelte'
  import Confirm from './Confirm.svelte'
  import GroupGate from './GroupGate.svelte'
  import LoadError from './LoadError.svelte'

  let { live, coord } = $props()

  let items = $state(null) // null until read
  let failed = $state('') // why it could not be read
  let busy = $state(false) // a change under way
  let heading
  let list = $state() // the <ol>
  const mounted = trackMounted()
  let reads = 0 // so only the latest read's answer is shown

  async function load() {
    const read = ++reads
    try {
      const answer = await api.getQueue(coord)
      if (read !== reads) return
      items = answer
      failed = ''
    } catch (error) {
      if (read !== reads) return
      items = null
      failed = errorText(error)
    }
  }

  onMount(load)

  // The track the group plays, as a key: its uri and title (a stream's title changes, its uri not).
  const playing = $derived.by(() => {
    const track = live.state?.groups.find((g) => g.coordinator_uuid === coord)?.track
    return JSON.stringify([track?.uri ?? null, track?.title ?? null])
  })
  let lastPlaying = null
  $effect(() => {
    const now = playing
    // Not on the first run (onMount reads it), nor during a change (which reads it after).
    if (lastPlaying !== null && now !== lastPlaying && !busy) load()
    lastPlaying = now
  })

  /**
   * Make a change, read the queue again, then run `refocus` once it is drawn. A change that ends
   * after the page has gone is only reported.
   */
  async function change(request, refocus) {
    if (busy) return
    busy = true
    try {
      await request()
    } catch (error) {
      toast.report(error)
    }
    if (!mounted()) return
    await load()
    busy = false
    await tick()
    if (mounted()) refocus()
  }

  /**
   * A change from a row's button. If that button had focus (keyboard, TV remote), focus goes to
   * the first of `actions` that is on in row `index` afterwards: e.g. the moved track's button.
   */
  function rowChange(request, index, actions) {
    const keyboard = list.contains(document.activeElement)
    // After the change the list may be gone (now empty) or redrawn: look it up again then.
    change(request, () => {
      if (!keyboard) return
      const rows = list?.children ?? []
      if (rows.length === 0) return heading.focus()
      const row = rows[Math.min(index, rows.length - 1)]
      const buttons = actions.map((a) => row.querySelector(`[data-action="${a}"]`))
      buttons.find((b) => b && !b.disabled)?.focus()
    })
  }

  const play = (i) => rowChange(() => api.playFromQueue(coord, i), i, ['play'])
  const up = (i) => rowChange(() => api.moveInQueue(coord, i, i - 1), i - 1, ['up', 'down'])
  const down = (i) => rowChange(() => api.moveInQueue(coord, i, i + 1), i + 1, ['down', 'up'])
  const remove = (i) => rowChange(() => api.removeFromQueue(coord, i), i, ['remove'])
  const clear = () => change(() => api.clearQueue(coord), () => heading.focus())
</script>

<h1 class="heading" id="queue-heading" tabindex="-1" bind:this={heading}>Queue</h1>

<GroupGate state={live.state} {coord}>
  {#snippet children(card)}
    <div class="bar">
      <p class="target">{groupTitle(card)}</p>
      <Confirm
        label="Clear queue"
        question="Clear {items?.length === 1 ? '' : 'all '}{plural(items?.length, 'track')} from the queue?"
        action="Clear"
        disabled={!items?.length || busy}
        onconfirm={clear}
      />
    </div>

    {#if failed}
      <LoadError text={failed} onretry={load} />
    {:else if !items}
      <p class="note">Loading…</p>
    {:else if items.length === 0}
      <p class="note">The queue is empty.</p>
    {:else}
      <ol class="list" aria-labelledby="queue-heading" aria-busy={busy} bind:this={list}>
        {#each items as item (item.index)}
          <li class="row">
            <button
              class="pick"
              type="button"
              data-action="play"
              aria-label="Play from {item.title}"
              onclick={() => play(item.index)}
            >
              <span class="num">{item.index + 1}</span>
              <span class="art-box"><Art src={item.art_url} /></span>
              <span class="text">
                <span class="title">{item.title}</span>
                {#if item.artist}<span class="artist">{item.artist}</span>{/if}
              </span>
            </button>
            <button
              class="icon"
              type="button"
              data-action="up"
              aria-label="Move {item.title} up"
              disabled={item.index === 0}
              onclick={() => up(item.index)}
            >
              <svg class="glyph" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                <path fill="none" stroke="currentColor" stroke-width="2.5" d="M6 15l6-6 6 6" />
              </svg>
            </button>
            <button
              class="icon"
              type="button"
              data-action="down"
              aria-label="Move {item.title} down"
              disabled={item.index === items.length - 1}
              onclick={() => down(item.index)}
            >
              <svg class="glyph" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                <path fill="none" stroke="currentColor" stroke-width="2.5" d="M6 9l6 6 6-6" />
              </svg>
            </button>
            <button
              class="icon"
              type="button"
              data-action="remove"
              aria-label="Remove {item.title}"
              onclick={() => remove(item.index)}
            >
              <svg class="glyph" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                <path fill="none" stroke="currentColor" stroke-width="2.5" d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          </li>
        {/each}
      </ol>
    {/if}
  {/snippet}
</GroupGate>

<style>
  .heading {
    margin-bottom: 4px;
  }

  .bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 8px;
  }

  .target {
    margin: 0 12px 0 0;
    color: var(--muted);
  }

  .note {
    color: var(--muted);
  }

  .list {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .list[aria-busy='true'] {
    opacity: 0.6;
  }

  .row {
    display: flex;
    align-items: center;
    border-bottom: 1px solid var(--border);
  }

  /* The track itself: tapping it plays the queue from there. */
  .pick {
    display: flex;
    flex: 1;
    align-items: center;
    min-width: 0;
    min-height: 64px;
    padding: 6px 4px 6px 0;
    border: none;
    background: transparent;
    color: var(--text);
    text-align: left;
    cursor: pointer;
  }

  .num {
    flex: none;
    width: 2em;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
    text-align: center;
  }

  .art-box {
    position: relative;
    flex: none;
    width: 48px;
    height: 48px;
    margin: 0 12px 0 4px;
  }

  .text {
    display: block;
    min-width: 0;
  }

  .title,
  .artist {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .title {
    font-weight: 600;
  }

  .artist {
    color: var(--muted);
    font-size: 0.9rem;
  }

  .icon {
    flex: none;
    width: 44px;
    height: 44px;
    margin-left: 2px;
    padding: 0;
    border: none;
    border-radius: 50%;
    background: transparent;
    color: var(--text);
    cursor: pointer;
  }

  .icon:disabled {
    opacity: 0.25;
    cursor: default;
  }

  .glyph {
    display: block;
    margin: 0 auto;
  }
</style>
