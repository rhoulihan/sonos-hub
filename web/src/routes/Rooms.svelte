<script>
  // The main screen, a mixer: a rack of channel strips, one per group (CH 1, CH 2… in order), and
  // "All rooms". The strip of the group the display shows (`shown`, its coordinator) has its
  // select LED lit. Stacked on a phone; from 900 px, side by side.
  import Key from '../kit/Key.svelte'
  import Rack from '../kit/Rack.svelte'
  import { party } from '../lib/api.js'
  import { groupCards, roomsByName } from '../lib/groups.js'
  import { toast } from '../lib/toast.svelte.js'
  import RoomCard from './RoomCard.svelte'

  let { live, shown = null } = $props()

  const cards = $derived(groupCards(live.state))
  const rooms = $derived(roomsByName(live.state))

  let partying = $state(false)

  async function allRooms() {
    partying = true
    try {
      await party()
    } catch (error) {
      toast.report(error)
    } finally {
      partying = false
    }
  }
</script>

<Rack label="Channels">
  <div class="header">
    <h1 class="heading" tabindex="-1">Rooms</h1>
    <Key disabled={partying || rooms.length < 2} onclick={allRooms}>All rooms</Key>
  </div>

  {#if !live.state}
    <p class="note">Connecting to the hub…</p>
  {:else if cards.length === 0}
    <p class="note">No speakers yet. Run Discover in <a href="#/settings">Settings</a>.</p>
  {:else}
    <div class="strips">
      {#each cards as card, i (card.key)}
        <RoomCard
          {card}
          {rooms}
          channel={i + 1}
          selected={Boolean(card.group) && card.key === shown}
          onerror={toast.report}
        />
      {/each}
    </div>
  {/if}
</Rack>

<style>
  .header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin: 0 2px 12px;
  }

  /* Silkscreened on the faceplate. */
  .heading {
    margin: 0;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }

  .note {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  /* From 900 px, the console: the strips side by side, wrapping (each spaces itself with its
     margins: Chrome 69 has no flex gap). */
  @media (min-width: 900px) {
    .strips {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-start;
      margin-right: -16px;
    }
  }
</style>
