<script>
  // The app's toast (lib/toast.svelte.js): above the nav, read out by screen readers.
  import { toast } from '../lib/toast.svelte.js'
</script>

<div class="region" role="status" aria-live="polite">
  {#if toast.text}<p class="toast">{toast.text}</p>{/if}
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
