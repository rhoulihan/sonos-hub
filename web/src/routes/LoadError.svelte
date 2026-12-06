<script>
  // A list that could not be read: why, and a button to read it again.
  let { text, onretry } = $props()
</script>

<p class="note">
  {text}.
  <button class="retry" type="button" onclick={onretry}>Try again</button>
</p>

<style>
  .note {
    color: var(--muted);
  }

  .retry {
    min-height: 44px;
    margin-left: 4px;
    padding: 0 16px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: transparent;
    color: var(--text);
    cursor: pointer;
  }
</style>
