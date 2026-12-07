<script>
  // A row of LED segments showing a level, `value` 0..100, lit from the left: the volume
  // *setting*, never a fake meter. Green for the first two thirds, amber to five sixths, red for
  // the rest (1-8, 9-10 and 11-12 of 12); unlit segments are their colour under a black film.
  // Decorative (aria-hidden): the level must also be said another way (the fader's value).
  // It fills its container's width; 8 px tall; no outer margin.
  let { value, segments = 12 } = $props()

  const lit = $derived(Math.min(segments, Math.max(0, Math.round((value / 100) * segments) || 0)))

  /** Segment `n` (1-based) of `count`: its colour band. */
  function band(n, count) {
    if (n * 12 <= count * 8) return 'green'
    if (n * 12 <= count * 10) return 'amber'
    return 'red'
  }
</script>

<div class="ladder" aria-hidden="true">
  {#each { length: segments }, i}
    {@const colour = band(i + 1, segments)}
    <span
      class="seg"
      class:green={colour === 'green'}
      class:amber={colour === 'amber'}
      class:red={colour === 'red'}
      class:on={i < lit}
    ></span>
  {/each}
</div>

<style>
  .ladder {
    display: flex;
    align-items: center;
  }

  /* As the Led: the colour is `color`, off under a black film, on glowing. */
  .seg {
    flex: 1;
    height: 8px;
    margin-right: 2px;
    border-radius: 1px;
    color: var(--led-green);
    background-color: currentColor;
    background-image: linear-gradient(rgba(0, 0, 0, 0.82), rgba(0, 0, 0, 0.82));
  }

  .seg:last-child {
    margin-right: 0;
  }

  .seg.amber {
    color: var(--amber);
  }

  .seg.red {
    color: var(--led-red);
  }

  .seg.on {
    background-image: none;
    box-shadow: 0 0 4px currentColor;
  }
</style>
