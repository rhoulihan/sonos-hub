<script>
  // A page about the group `coord` leads (Picker, Queue): `children(card)` once the state has that
  // group, else why not. A link can outlive its group: its rooms regrouped, or it went offline.
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import { groupCard } from '../lib/groups.js'

  let { state, coord, children } = $props()

  const card = $derived(groupCard(state, coord))
</script>

{#if !state}
  <p class="note">Connecting to the hub…</p>
{:else if !card}
  <Panel>
    <p class="gone">
      This group is gone: its rooms were regrouped or went offline. <Key href="#/" icon="rooms"
        >Back to Rooms</Key
      >
    </p>
  </Panel>
{:else}
  {@render children(card)}
{/if}

<style>
  .note {
    color: var(--muted);
  }

  .gone {
    margin: 0;
    padding: 8px 10px;
    color: var(--muted);
  }
</style>
