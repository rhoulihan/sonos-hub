<script>
  // The queue of the group `coord` leads, as a rack unit, a track index: a row per track on a
  // panel (its number in two digits, title, artist, and length on the right), the track playing
  // lit amber with ▶. A tap on a row plays the queue from there. EDIT gives each row ▲ ▼ ✕ keys to
  // move or remove it; CLEAR empties the queue, once confirmed.
  //
  // The queue is not in the live state, so it is read again after every change, and whenever the
  // group's track changes (the Sonos app, or the queue playing on, may have changed it). Changes
  // go one at a time, since each may shift the indexes the next one names.
  //
  // While the page is open the display carries its context: the rooms ('KITCHEN+DEN'), the track
  // playing of how many ('TRACK 03 OF 23'; how many alone, '23 TRACKS', while the queue isn't the
  // source), and the time to the end of the queue, the rest of the track playing and every track
  // after it ('LEFT 1:32:10'), counting down while it plays. That line is left out when a length
  // or the position it needs is unknown, and while shuffle or repeat is on (what plays next is
  // then not the rest of the list). The hub lists a queue's first 1000 entries only: a list that
  // long may be cut short, so it counts as '1000+' and has no LEFT line. Cleared on leaving.
  import { onDestroy, onMount, tick } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Rack from '../kit/Rack.svelte'
  import * as api from '../lib/api.js'
  import { display } from '../lib/display.svelte.js'
  import { trackPosition } from '../lib/dots/beat.js'
  import { errorText, hmmss, mss, pad2, plural, tally } from '../lib/format.js'
  import { groupCard, groupTitle } from '../lib/groups.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Confirm from './Confirm.svelte'
  import GroupGate from './GroupGate.svelte'
  import LoadError from './LoadError.svelte'

  let { live, coord } = $props()

  /** The most entries the hub lists (soco_library.QUEUE_LIMIT): a list this long may go on. */
  const QUEUE_LIMIT = 1000

  let items = $state(null) // null until read
  let failed = $state('') // why it could not be read
  let busy = $state(false) // a change under way
  let editing = $state(false) // EDIT: the rows show their move and remove keys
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
    // Nothing left to edit: EDIT goes off, rather than come back on by itself with new tracks.
    if (!items?.length) editing = false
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

  // ---- The display's context -----------------------------------------------------------------

  const card = $derived(groupCard(live.state, coord))
  const group = $derived(card?.group ?? null)
  // The list read may be only the queue's start.
  const capped = $derived(items?.length >= QUEUE_LIMIT)
  // The entry playing (from 1), while the queue is the source and the list read has it.
  const current = $derived(
    items && group?.queue_position > 0 && group.queue_position <= items.length
      ? group.queue_position
      : null,
  )
  // How many entries: '23', or '1000+' for a list that may be cut short.
  const count = $derived(capped ? `${items.length}+` : String(items?.length ?? 0))

  // The clock LEFT counts down by: it ticks only while the group plays.
  let nowMs = $state(Date.now())
  const running = $derived(group?.transport === 'PLAYING')
  $effect(() => {
    if (!running) return
    nowMs = Date.now()
    const ticking = setInterval(() => (nowMs = Date.now()), 1000)
    return () => clearInterval(ticking)
  })

  // Strings, so a hub update that changes none of them sets nothing.
  const roomsLine = $derived(
    card ? card.rooms.map((room) => room.name.toUpperCase()).join('+') : '',
  )
  const trackLine = $derived.by(() => {
    if (!items) return ''
    // Past the end of a cut-short list, the entry playing is still a place in the queue.
    const at = current ?? (capped && group?.queue_position > 0 ? group.queue_position : null)
    if (at) return `TRACK ${pad2(at)} OF ${capped ? count : pad2(items.length)}`
    return tally(items.length, 'track', capped)
  })
  const leftLine = $derived.by(() => {
    if (!current || capped || !(group.duration_s > 0)) return ''
    // Shuffled or repeating, what plays next isn't the rest of the list.
    if (group.shuffle === true || (group.repeat && group.repeat !== 'off')) return ''
    // Never earlier than the state's arrival: the clock may not have ticked since.
    const at = Math.max(nowMs, live.receivedAtMs ?? 0)
    const position = trackPosition(group, live.sentAt, live.receivedAtMs, at)
    if (position == null) return ''
    let left = group.duration_s - position
    for (const item of items.slice(current)) {
      if (!(item.duration_s > 0)) return ''
      left += item.duration_s
    }
    // Rounded up: the track's length less its position as the display shows it (whole seconds).
    return `LEFT ${hmmss(Math.ceil(left))}`
  })

  $effect(() => {
    display.setContext(roomsLine ? [roomsLine, trackLine, leftLine].filter(Boolean) : null)
  })
  onDestroy(() => display.setContext(null))

  // ---- Changes -------------------------------------------------------------------------------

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

  const editable = $derived(!!items?.length)
  const question = $derived.by(() => {
    if (capped) return `Clear all ${count} tracks from the queue?`
    const n = items?.length
    return `Clear ${n === 1 ? '' : 'all '}${plural(n, 'track')} from the queue?`
  })
</script>

<Rack label="Track index">
  <h1 class="heading" id="queue-heading" tabindex="-1" bind:this={heading}>Queue</h1>

  <GroupGate state={live.state} {coord}>
    {#snippet children(card)}
      <div class="index">
        <p class="target">{groupTitle(card)}</p>

        <!-- Above the list, not under it as in the mockup: in reach however long the queue. -->
        <div class="keys">
          <span class="slot">
            <Confirm
              label="Clear"
              name="Clear queue"
              {question}
              action="Clear"
              icon="trash"
              disabled={!items?.length || busy}
              onconfirm={clear}
            />
          </span>
          <span class="slot">
            <Key
              led="amber"
              lit={editing && editable}
              pressed={editing && editable}
              label="Edit queue"
              icon="edit"
              disabled={!editable}
              onclick={() => (editing = !editing)}>Edit</Key
            >
          </span>
        </div>

        {#if failed}
          <LoadError text={failed} onretry={load} />
        {:else if !items}
          <p class="note">Loading…</p>
        {:else if items.length === 0}
          <p class="note">The queue is empty.</p>
        {:else}
          <Panel>
            <ol class="rows" aria-labelledby="queue-heading" aria-busy={busy} bind:this={list}>
              {#each items as item (item.index)}
                {@const lit = item.index + 1 === card.group.queue_position}
                <li class="row" class:playing={lit}>
                  <!-- A block: Chrome before 83 can't make a <button> a flex container, so the
                       .face inside it lines up the parts. -->
                  <button
                    class="pick"
                    type="button"
                    data-action="play"
                    aria-label="Play from {item.title}"
                    aria-current={lit ? 'true' : undefined}
                    onclick={() => play(item.index)}
                  >
                    <span class="face">
                      <span class="mark-box">
                        {#if lit}
                          <svg class="mark" viewBox="0 0 8 10" aria-hidden="true">
                            <path d="M0 0L8 5L0 10Z" fill="currentColor" />
                          </svg>
                        {/if}
                      </span>
                      <span class="num" class:lit class:wide={items.length >= 100}
                        >{pad2(item.index + 1)}</span
                      >
                      <span class="text">
                        <span class="title" class:lit>{item.title}</span>
                        {#if item.artist}<span class="artist">{item.artist}</span>{/if}
                      </span>
                      {#if item.duration_s > 0}
                        <span class="length">{mss(item.duration_s)}</span>
                      {/if}
                    </span>
                  </button>
                  {#if editing}
                    <span class="edits">
                      <Key
                        size="sm"
                        data-action="up"
                        label="Move {item.title} up"
                        disabled={item.index === 0}
                        onclick={() => up(item.index)}
                      >
                        <svg class="glyph" viewBox="0 0 12 12" aria-hidden="true">
                          <path d="M6 1.5L11.5 10.5H0.5Z" fill="currentColor" />
                        </svg>
                      </Key>
                      <Key
                        size="sm"
                        data-action="down"
                        label="Move {item.title} down"
                        disabled={item.index === items.length - 1}
                        onclick={() => down(item.index)}
                      >
                        <svg class="glyph" viewBox="0 0 12 12" aria-hidden="true">
                          <path d="M6 10.5L11.5 1.5H0.5Z" fill="currentColor" />
                        </svg>
                      </Key>
                      <Key
                        size="sm"
                        data-action="remove"
                        label="Remove {item.title}"
                        onclick={() => remove(item.index)}
                      >
                        <svg class="glyph" viewBox="0 0 12 12" aria-hidden="true">
                          <path
                            d="M1.5 1.5L10.5 10.5M10.5 1.5L1.5 10.5"
                            fill="none"
                            stroke="currentColor"
                            stroke-width="2"
                          />
                        </svg>
                      </Key>
                    </span>
                  {/if}
                </li>
              {/each}
            </ol>
          </Panel>
        {/if}
      </div>
    {/snippet}
  </GroupGate>
</Rack>

<style>
  /* Silkscreened on the faceplate. */
  .heading {
    margin: 0 2px 4px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }

  /* The keys and the list, at most --list-width wide, at the rack's left. */
  .index {
    max-width: var(--list-width);
  }

  .target {
    margin: 0 2px 10px;
    color: var(--muted);
  }

  .note {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  /* CLEAR and EDIT, each at least 96 px wide. A slot is a grid so the key fills it; CLEAR's
     question, when it asks, widens its slot and EDIT moves along or under it. The keys reach 6 px
     past the list on the right, so a slot's own 6 px margin ends level with it. */
  .keys {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    margin: 0 -6px 8px 0;
  }

  .slot {
    display: grid;
    min-width: 96px;
    margin: 0 6px 4px 0;
  }

  .rows {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .rows[aria-busy='true'] {
    opacity: 0.6;
  }

  /* Rows ruled off in black, with a faint highlight under each rule. In EDIT a narrow row puts
     its keys on a line of their own, at the right, rather than squeeze the title. */
  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    border-bottom: 1px solid var(--border);
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  .row:last-child {
    border-bottom: 0;
    box-shadow: none;
  }

  /* The track playing: an amber wash, fading to the right. */
  .row.playing {
    background-image: linear-gradient(90deg, var(--amber-wash), var(--amber-wash-end));
  }

  .pick {
    display: block;
    flex: 1 1 200px;
    min-width: 0;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--text);
    text-align: left;
    cursor: pointer;
  }

  .face {
    display: flex;
    align-items: center;
    min-height: 52px;
    padding: 6px 8px 6px 4px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
  }

  .mark-box {
    flex: none;
    width: 12px;
    line-height: 0;
  }

  .mark {
    display: block;
    width: 8px;
    height: 10px;
    color: var(--amber);
    filter: drop-shadow(0 0 3px var(--amber-glow));
  }

  .num {
    flex: none;
    width: 24px;
    white-space: nowrap;
    color: var(--muted);
    font-size: 15px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
  }

  /* From 100 entries: room for numbers up to 1000, the most the hub lists. */
  .num.wide {
    width: 34px;
  }

  .text {
    flex: 1;
    min-width: 0;
    margin-left: 6px;
  }

  .title,
  .artist {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .title {
    font-size: 17px;
    font-weight: 600;
    letter-spacing: 0.02em;
    line-height: 1.2;
  }

  .artist {
    color: var(--muted);
    font-size: 14px;
    letter-spacing: 0.03em;
  }

  /* The playing row's number and title, lit. */
  .num.lit,
  .title.lit {
    color: var(--amber);
    text-shadow: 0 0 6px var(--amber-glow);
  }

  .length {
    flex: none;
    margin-left: 8px;
    color: var(--muted);
    font-size: 15px;
    font-variant-numeric: tabular-nums;
  }

  /* ▲ ▼ ✕, 44 px keys. */
  .edits {
    display: grid;
    flex: none;
    grid-template-columns: 44px 44px 44px;
    grid-gap: 4px;
    padding: 4px 8px 6px 0;
  }

  .glyph {
    display: block;
    width: 12px;
    height: 12px;
  }
</style>
