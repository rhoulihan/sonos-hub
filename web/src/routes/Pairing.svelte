<script>
  // Settings › Rooms › Pair…: make `room` and another room one stereo pair, as the Sonos app does.
  // It offers the other online rooms of its model that are one speaker each; the one chosen and
  // `room` are the pair's two speakers, and the one put on the left names it. Pairing changes the
  // house, so Pair asks first (Confirm). Two rooms pair only when each plays on its own: if either
  // is grouped, it says so, and Pair is off. The hub checks it all again, and says why it refused.
  //
  // `room` is the live state's (`live`). `onclose()`: Close, or Escape anywhere in the panel.
  // `onpaired(left)`: the pair is made, and is the room `left`.
  import { tick } from 'svelte'
  import Key from '../kit/Key.svelte'
  import * as api from '../lib/api.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Confirm from './Confirm.svelte'

  let { room, live, onclose, onpaired } = $props()

  const mounted = trackMounted()
  const ID = 'pairing' // one panel in the page: its elements' ids start so

  // The rooms it can pair with: online, one speaker, and of its model, by name.
  const candidates = $derived(
    Object.values(live.state?.rooms ?? {})
      .filter(
        (other) =>
          other.uuid !== room.uuid &&
          other.model === room.model &&
          other.online &&
          other.member_uuids.length === 1 &&
          !other.stereo_pair,
      )
      .sort((a, b) => a.name.localeCompare(b.name)),
  )

  let partnerUuid = $state(null) // the room chosen to pair with
  let leftUuid = $state(null) // the room chosen for the left; null: `room`
  let sending = $state(false)
  let panel = $state()
  let closeButton = null // Close, while it is drawn
  const keepClose = (node) => {
    closeButton = node
    return () => {
      if (closeButton === node) closeButton = null
    }
  }

  // Until one is chosen, the only room it can pair with is.
  const partner = $derived(
    partnerUuid === null
      ? candidates.length === 1
        ? candidates[0]
        : null
      : (candidates.find((other) => other.uuid === partnerUuid) ?? null),
  )
  const left = $derived(partner && partner.uuid === leftUuid ? partner : room)
  const right = $derived(left.uuid === room.uuid ? partner : room)

  /** Whether room `uuid` plays on its own: a pair's two speakers must. */
  const alone = (uuid) =>
    (live.state?.groups ?? []).some((g) => g.room_uuids.length === 1 && g.room_uuids[0] === uuid)
  const grouped = $derived([room, ...(partner ? [partner] : [])].filter((r) => !alone(r.uuid)))
  const problem = $derived(
    grouped.length === 2
      ? `${grouped[0].name} and ${grouped[1].name} are grouped with other rooms: ungroup them first`
      : grouped.length === 1
        ? `${grouped[0].name} is grouped with other rooms: ungroup it first`
        : '',
  )

  /** Focus the choice made, else the first one, else Close. */
  export function focus() {
    const input = panel?.querySelector('input:checked') ?? panel?.querySelector('input')
    ;(input ?? closeButton)?.focus()
  }

  function choosePartner(uuid) {
    partnerUuid = uuid
    leftUuid = null // a choice made for another room is no choice for this one
  }

  function escape(event) {
    if (event.key === 'Escape') onclose()
  }

  async function pair() {
    const [l, r] = [left, right]
    sending = true
    try {
      await api.createPair(l.uuid, r.uuid)
      toast.show(`Paired ${l.name} and ${r.name}`)
      if (mounted()) onpaired(l.uuid)
    } catch (error) {
      toast.report(error)
      if (mounted()) {
        await tick()
        focus()
      }
    } finally {
      sending = false
    }
  }
</script>

<!-- Escape anywhere in it closes it; in Pair's question, Confirm takes it for the question. -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div
  class="pairing"
  role="group"
  aria-label="Pair {room.name}"
  bind:this={panel}
  onkeydown={escape}
>
  <div class="top">
    <span class="title">Pair {room.name} with another {room.model}</span>
    <span class="close"
      ><Key size="sm" icon="close" {@attach keepClose} onclick={onclose}>Close</Key></span
    >
  </div>
  {#if candidates.length === 0}
    <p class="hint">No other {room.model} is online to pair with.</p>
  {:else}
    <fieldset class="choices">
      <legend class="legend">Pair with</legend>
      {#each candidates as other (other.uuid)}
        <label class="option">
          <input
            class="radio"
            type="radio"
            name="{ID}-partner"
            value={other.uuid}
            checked={other.uuid === partner?.uuid}
            aria-describedby={problem ? `${ID}-problem` : undefined}
            onchange={() => choosePartner(other.uuid)}
          />
          <span class="option-name">{other.name}</span>
        </label>
      {/each}
    </fieldset>
    {#if partner}
      <fieldset class="choices">
        <legend class="legend">Left speaker</legend>
        {#each [room, partner] as speaker (speaker.uuid)}
          <label class="option">
            <input
              class="radio"
              type="radio"
              name="{ID}-left"
              value={speaker.uuid}
              checked={speaker.uuid === left.uuid}
              aria-describedby={problem ? `${ID}-problem` : undefined}
              onchange={() => (leftUuid = speaker.uuid)}
            />
            <span class="option-name">{speaker.name}</span>
          </label>
        {/each}
      </fieldset>
      <p class="hint">The pair will be called {left.name}.</p>
    {/if}
    {#if problem}<p class="problem" id="{ID}-problem">{problem}</p>{/if}
    <div class="buttons">
      <Confirm
        label="Pair"
        question="The two speakers will become one room, named after the left speaker"
        action="Pair"
        icon="pair"
        disabled={!partner || !!problem || sending}
        onconfirm={pair}
      />
    </div>
  {/if}
</div>

<style>
  .pairing {
    width: 100%;
    max-width: 480px;
  }

  .top {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  /* Silkscreened. */
  .title {
    flex: 1 1 auto;
    min-width: 0;
    margin-right: 12px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }

  .close {
    display: flex;
    flex: none;
  }

  .choices {
    margin: 8px 0 0;
    padding: 0;
    border: none;
  }

  .legend {
    padding: 0;
    color: var(--muted);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
  }

  .option {
    display: flex;
    align-items: center;
    min-height: 44px;
    border-bottom: 1px solid #000;
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05);
    cursor: pointer;
  }

  /* A radio drawn as a panel lamp: a dark well, lit amber when chosen. */
  .radio {
    flex: none;
    width: 18px;
    height: 18px;
    margin: 0 12px 0 2px;
    border-radius: 50%;
    background: var(--well);
    box-shadow:
      inset 0 1px 3px #000,
      0 0 0 1px rgba(255, 255, 255, 0.12);
    -webkit-appearance: none;
    appearance: none;
    cursor: pointer;
  }

  .radio:checked {
    background: var(--amber);
    box-shadow:
      0 0 6px var(--amber-glow),
      0 0 0 1px rgba(255, 255, 255, 0.12);
  }

  .radio:focus {
    outline: 2px solid var(--amber);
    outline-offset: 2px;
  }

  .option-name {
    flex: 1 1 auto;
    min-width: 0;
  }

  .hint {
    margin: 8px 0 0;
    color: var(--muted);
  }

  .problem {
    margin: 8px 0 0;
    color: var(--danger);
  }

  .buttons {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    margin-top: 12px;
  }
</style>
