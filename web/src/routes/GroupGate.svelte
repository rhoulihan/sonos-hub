<script>
  // A page about the group `coord` leads (Picker, Queue): `children(card)` once the state has that
  // group, else why not. A link can outlive its group: its rooms regrouped, or it went offline.
  import { groupCard } from '../lib/groups.js'

  let { state, coord, children } = $props()

  const card = $derived(groupCard(state, coord))
</script>

{#if !state}
  <p class="note">Connecting to the hub…</p>
{:else if !card}
  <p class="note">
    This group is gone: its rooms were regrouped or went offline. <a href="#/">Back to Rooms</a>
  </p>
{:else}
  {@render children(card)}
{/if}

<style>
  .note {
    color: var(--muted);
  }
</style>
