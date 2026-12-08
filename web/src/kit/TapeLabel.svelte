<script>
  // A strip of cream masking tape with `text` written on it, stuck on slightly askew (−1.2°).
  // The text keeps its case for screen readers; the tape shows it in capitals. One line, cut short
  // with an ellipsis; with `wrap`, a long text goes on to more lines instead (a channel strip's
  // name, which must be read whole).
  let { text, wrap = false } = $props()
</script>

<span class="tape" class:wrap>{text}</span>

<style>
  .tape {
    display: inline-block;
    max-width: 100%;
    padding: 1px 8px 0;
    overflow: hidden;
    background: var(--tape);
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.6);
    color: var(--tape-ink);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.12em;
    text-overflow: ellipsis;
    text-transform: uppercase;
    white-space: nowrap;
    transform: rotate(-1.2deg);
  }

  .tape.wrap {
    white-space: normal;
  }
</style>
