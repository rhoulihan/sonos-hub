<script>
  import { artSrc } from '../lib/dots/art.js'

  // Cover art or a station logo, filling its box (which must be position: relative and sized).
  // A glyph shows in its place until the image has loaded, and stays when there is none or it
  // fails to load, or never does (a speaker's /getaa can hang): never a blank box.
  // `glyph`: 'note' (a song, album or playlist), 'radio' (a station) or 'heart' (Liked Songs).
  // On an https page, http art comes through the hub (artSrc): the page may not load it itself.
  let { src, glyph = 'note' } = $props()

  const url = $derived(src ? artSrc(src) : null)
  let broken = $state(null) // the last url that failed
  let loaded = $state(null) // the last url that loaded
  const shown = $derived(url && url !== broken ? url : null)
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
      {:else if glyph === 'heart'}
        <path
          fill="currentColor"
          d="M12 21l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21z"
        />
      {:else}
        <path fill="none" stroke="currentColor" stroke-width="2" d="M9 17V5l10-2v12" />
        <circle fill="currentColor" cx="6.5" cy="17" r="2.5" />
        <circle fill="currentColor" cx="16.5" cy="15" r="2.5" />
      {/if}
    </svg>
  </span>
{/if}
{#if shown}
  <!-- Over the glyph, and hidden until it has loaded. No referrer: the hub's address is no
       business of Spotify's or a station's site. -->
  <img
    class="art"
    class:loading={!ready}
    src={shown}
    alt=""
    referrerpolicy="no-referrer"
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
