<script>
  // The main screen: a card per group, "All rooms", and a toast when a command fails.
  import { party } from '../lib/api.js'
  import { groupCards, roomsByName } from '../lib/groups.js'
  import RoomCard from './RoomCard.svelte'
  import Toast from './Toast.svelte'

  let { live } = $props()

  const cards = $derived(groupCards(live.state))
  const rooms = $derived(roomsByName(live.state))

  let toast
  const report = (error) => toast.report(error)

  let partying = $state(false)

  async function allRooms() {
    partying = true
    try {
      await party()
    } catch (error) {
      report(error)
    } finally {
      partying = false
    }
  }
</script>

<div class="header">
  <h1 class="heading" tabindex="-1">Rooms</h1>
  <button class="party" type="button" disabled={partying || rooms.length < 2} onclick={allRooms}>
    All rooms
  </button>
</div>

{#if !live.state}
  <p class="note">Connecting to the hub…</p>
{:else if cards.length === 0}
  <p class="note">No speakers yet. Run Discover in <a href="#/settings">Settings</a>.</p>
{:else}
  <div class="cards">
    {#each cards as card (card.key)}
      <RoomCard {card} {rooms} onerror={report} />
    {/each}
  </div>
{/if}

<Toast bind:this={toast} />

<style>
  .header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 16px;
  }

  .heading {
    margin: 0;
  }

  .party {
    min-height: 44px;
    padding: 0 18px;
    border: 1px solid var(--accent);
    border-radius: 999px;
    background: transparent;
    color: var(--accent);
    font-weight: 600;
    cursor: pointer;
  }

  .party:disabled {
    opacity: 0.5;
    cursor: default;
  }

  .note {
    color: var(--muted);
  }

  .cards {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    grid-gap: 16px;
    align-items: start;
  }

  @media (min-width: 700px) {
    .cards {
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    }
  }
</style>
