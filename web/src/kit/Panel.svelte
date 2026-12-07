<script>
  // A module set into the rack face. 'panel': a recessed dark plate for lists and controls (no
  // padding: rows bring their own). 'well': the deeper, near-black bezelled well the display sits
  // in. No outer margin: the container spaces panels.
  // `variant`: 'panel' | 'well'.
  let { variant = 'panel', children } = $props()
</script>

<div class="panel" class:well={variant === 'well'}>
  {@render children?.()}
</div>

<style>
  .panel {
    border-radius: 4px;
    background: var(--bg);
    box-shadow:
      inset 0 1px 3px #000,
      0 1px 0 rgba(255, 255, 255, 0.07);
    color: var(--text);
  }

  .panel.well {
    padding: 5px;
    background: var(--well);
    box-shadow:
      inset 0 3px 10px #000,
      0 0 0 2px rgba(255, 255, 255, 0.08),
      0 1px 0 3px rgba(255, 255, 255, 0.08);
  }
</style>
