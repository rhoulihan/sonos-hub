<script>
  // Cover art or a station logo, filling its box (which must be position: relative and sized),
  // or a glyph in its place when there is none or it fails to load. `glyph`: 'note' or 'radio'.
  let { src, glyph = 'note' } = $props()

  let broken = $state(null)
  const shown = $derived(src && src !== broken ? src : null)
</script>

{#if shown}
  <img class="art" src={shown} alt="" onerror={() => (broken = shown)} />
{:else}
  <!-- A span, so the art may sit inside a button. -->
  <span class="art blank" aria-hidden="true">
    <svg class="glyph" viewBox="0 0 24 24">
      {#if glyph === 'radio'}
        <rect fill="none" stroke="currentColor" stroke-width="2" x="3" y="8" width="18" height="12" rx="2" />
        <path fill="none" stroke="currentColor" stroke-width="2" d="M7 8l10-5" />
        <circle fill="currentColor" cx="15.5" cy="14" r="2.5" />
        <path fill="currentColor" d="M6 12h4v1.5H6zM6 15h4v1.5H6z" />
      {:else}
        <path fill="none" stroke="currentColor" stroke-width="2" d="M9 17V5l10-2v12" />
        <circle fill="currentColor" cx="6.5" cy="17" r="2.5" />
        <circle fill="currentColor" cx="16.5" cy="15" r="2.5" />
      {/if}
    </svg>
  </span>
{/if}

<style>
  .art {
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    border-radius: 8px;
    background: var(--placeholder);
    object-fit: cover;
  }

  .art.blank {
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--muted);
  }

  .glyph {
    width: 40%;
    height: 40%;
  }
</style>
