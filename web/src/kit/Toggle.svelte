<script>
  // A bat-handle toggle switch: a real <button role="switch">, the lever up and "ON" lit amber
  // when `checked`, down and dark when not, with `label` printed under it (its accessible name).
  // At least 88 px wide, about 76 px tall; no outer margin.
  //
  // A click flips it at once and calls `onchange(next)`; `checked` sets it. The flip is local and
  // holds until `checked` changes, so a caller that must undo it after a failed request either
  // uses bind:checked (setting it back reverts the lever) or owns the state: sets its own value
  // in onchange and back on failure, so `checked` changes twice.
  // Any other attribute goes to the button: an aria-label when the switch's name is fuller than
  // its printed label (LIGHT: 'Status light'), an aria-describedby for a line that explains it.
  let { checked = $bindable(false), label, onchange, disabled = false, ...rest } = $props()

  function flip() {
    checked = !checked
    onchange?.(checked)
  }
</script>

<button
  {...rest}
  class="toggle"
  type="button"
  role="switch"
  aria-checked={checked}
  {disabled}
  onclick={flip}
>
  <svg class="bat" width="44" height="60" viewBox="0 0 44 60" aria-hidden="true">
    <text class="word" class:lit={checked} x="22" y="9" text-anchor="middle">ON</text>
    <circle class="bezel" cx="22" cy="34" r="11" />
    <circle class="nut" cx="22" cy="34" r="7" />
    <!-- The lever: a dark edge under a bright shaft, from the pivot up or down. -->
    <line class="edge" x1="22" y1="34" x2="22" y2={checked ? 14 : 54} />
    <line class="lever" x1="22" y1="34" x2="22" y2={checked ? 14 : 54} />
  </svg>
  <span class="name">{label}</span>
</button>

<style>
  .toggle {
    display: inline-block;
    min-width: 88px;
    padding: 0 4px 2px;
    border: 0;
    border-radius: 4px;
    background: transparent;
    color: var(--text);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    text-align: center;
    vertical-align: top;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }

  .toggle:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .bat {
    display: block;
    margin: 0 auto;
  }

  .word {
    fill: var(--muted);
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.08em;
  }

  .word.lit {
    fill: var(--amber);
  }

  .bezel {
    fill: var(--metal-lo);
    stroke: #000;
    stroke-opacity: 0.8;
  }

  .nut {
    fill: var(--metal);
    stroke: #000;
    stroke-opacity: 0.6;
  }

  .edge {
    stroke: #000;
    stroke-opacity: 0.55;
    stroke-width: 7;
    stroke-linecap: round;
  }

  .lever {
    stroke: var(--metal-hi);
    stroke-width: 4;
    stroke-linecap: round;
  }

  .name {
    display: block;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.12em;
    line-height: 1.3;
    text-transform: uppercase;
  }
</style>
