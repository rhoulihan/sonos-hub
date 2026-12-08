<script>
  // A 6 px panel lamp: dim in its colour when off, glowing when on. Decorative (aria-hidden): what
  // it shows must also be said another way (aria-pressed, aria-current, text).
  // `color`: 'amber' | 'green' | 'red'.
  let { color = 'amber', on = false } = $props()
</script>

<span
  class="led"
  class:amber={color === 'amber'}
  class:green={color === 'green'}
  class:red={color === 'red'}
  class:on
  aria-hidden="true"
></span>

<style>
  /* The colour is `color`, so one off and one on rule serve all three. Off is the colour under a
     black film. */
  .led {
    display: inline-block;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    vertical-align: middle;
    color: var(--amber);
    background-color: currentColor;
    background-image: linear-gradient(rgba(0, 0, 0, 0.82), rgba(0, 0, 0, 0.82));
  }

  .led.green {
    color: var(--led-green);
  }

  .led.red {
    color: var(--led-red);
  }

  .led.on {
    background-image: none;
    box-shadow: 0 0 6px currentColor;
  }
</style>
