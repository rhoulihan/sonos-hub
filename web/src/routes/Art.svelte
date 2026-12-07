<script>
  // Cover art or a station logo, filling its box (which must be position: relative and sized).
  // A glyph shows in its place until the image has loaded, and stays when there is none or it
  // fails to load, or never does (a speaker's /getaa can hang): never a blank box.
  // `glyph`: 'note' or 'radio'.
  let { src, glyph = 'note' } = $props()

  let broken = $state(null) // the last src that failed
  let loaded = $state(null) // the last src that loaded
  const shown = $derived(src && src !== broken ? src : null)
  const ready = $derived(Boolean(shown) && shown === loaded)
</script>

{#if !ready}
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
{#if shown}
  <!-- Over the glyph, and hidden until it has loaded. -->
  <img
    class="art"
    class:loading={!ready}
    src={shown}
    alt=""
    onload={() => (loaded = shown)}
    onerror={() => (broken = shown)}
  />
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

  .art.loading {
    visibility: hidden;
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
