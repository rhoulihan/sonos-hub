<script>
  // A list that could not be read: why, on a panel, and a key to read it again.
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'

  let { text, onretry } = $props()
</script>

<Panel>
  <p class="note">{text}. <Key icon="retry" onclick={onretry}>Try again</Key></p>
</Panel>

<style>
  .note {
    margin: 0 0 8px;
    padding: 8px 10px;
    color: var(--muted);
  }
</style>
