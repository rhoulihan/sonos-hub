<script>
  // A rack unit: a black faceplate with an ear at each side, `label` silkscreened at the top right
  // (with `badge`, the model badge, at the top left), then `children`. The ears are thin strips on
  // phones; from 600 px wide they are full ears with two screw slots each. Under 360 px its sides
  // are a little thinner, for the room the display's key row needs.
  // One badge on the screen: the display's rack has it ('SH-1400'); the pages' racks have none.
  let { badge = null, label, children } = $props()
</script>

<div class="rack">
  <span class="ear left" aria-hidden="true">
    <span class="slot top"></span><span class="slot bottom"></span>
  </span>
  <span class="ear right" aria-hidden="true">
    <span class="slot top"></span><span class="slot bottom"></span>
  </span>
  <div class="silk" class:bare={!badge}>
    {#if badge}<b class="badge">{badge}</b>{/if}
    <span class="label">{label}</span>
  </div>
  {@render children?.()}
</div>

<style>
  .rack {
    position: relative;
    padding: 10px 14px;
    border-radius: 6px;
    background-image: linear-gradient(180deg, var(--panel-1), var(--panel-0));
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.12),
      0 10px 24px rgba(0, 0, 0, 0.45);
    color: var(--text);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
  }

  /* --panel-1 with a sheen to the outside edge and a shadow towards the face. */
  .ear {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 6px;
    background-color: var(--panel-1);
  }

  .ear.left {
    left: 0;
    border-radius: 6px 0 0 6px;
    background-image: linear-gradient(90deg, rgba(255, 255, 255, 0.04), rgba(0, 0, 0, 0.25));
  }

  .ear.right {
    right: 0;
    border-radius: 0 6px 6px 0;
    background-image: linear-gradient(90deg, rgba(0, 0, 0, 0.25), rgba(255, 255, 255, 0.04));
  }

  .slot {
    display: none;
    position: absolute;
    left: 4px;
    width: 10px;
    height: 16px;
    border-radius: 5px;
    background: var(--well);
    box-shadow:
      inset 0 1px 2px #000,
      0 1px 0 rgba(255, 255, 255, 0.1);
  }

  .slot.top {
    top: 14px;
  }

  .slot.bottom {
    bottom: 14px;
  }

  .silk {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin: 0 2px 8px;
    text-transform: uppercase;
  }

  /* No badge: the label keeps its place at the right. */
  .silk.bare {
    justify-content: flex-end;
  }

  .badge {
    flex: none;
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0.2em;
  }

  .label {
    min-width: 0;
    margin-left: 12px;
    overflow: hidden;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.14em;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* A narrow phone (320 px): a little more room inside, for the display's row of six keys. */
  @media (max-width: 359px) {
    .rack {
      padding: 10px;
    }
  }

  @media (min-width: 600px) {
    .rack {
      padding: 10px 26px;
    }

    .ear {
      width: 18px;
    }

    .slot {
      display: block;
    }
  }
</style>
