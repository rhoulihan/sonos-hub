<script>
  // A view's toast: a short message above the nav for a few seconds, read out by screen readers.
  // `report(error)` says why a request failed; `show(text)` says anything else.
  import { onDestroy } from 'svelte'
  import { ApiError } from '../lib/api.js'
  import { errorText } from '../lib/format.js'

  let text = $state('')
  let timer
  onDestroy(() => clearTimeout(timer))

  export function show(message) {
    text = message
    clearTimeout(timer)
    timer = setTimeout(() => (text = ''), 4000)
  }

  export function report(error) {
    if (!(error instanceof ApiError)) console.error(error) // a bug, not the hub saying no
    show(errorText(error))
  }
</script>

<div class="region" role="status" aria-live="polite">
  {#if text}<p class="toast">{text}</p>{/if}
</div>

<style>
  .region {
    position: fixed;
    right: 16px;
    bottom: calc(var(--nav-height) + 16px + env(safe-area-inset-bottom));
    left: 16px;
    z-index: 3;
    text-align: center;
    pointer-events: none;
  }

  .toast {
    display: inline-block;
    max-width: 480px;
    margin: 0;
    padding: 12px 16px;
    border-radius: 10px;
    background: var(--toast-bg);
    color: var(--toast-text);
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
  }
</style>
