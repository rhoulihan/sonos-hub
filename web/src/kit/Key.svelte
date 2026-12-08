<script>
  // A hardware key: a real <button>, at least 44×44 px, with an optional LED in its top right
  // corner, lit by `lit`. `pressed` (when given) is its aria-pressed, for keys that toggle;
  // `current` (when given) its aria-current, for a selector key on its own page ('page');
  // `label` (when given) its aria-label, a spoken name for a terse legend (DISP: 'Display mode').
  // `href` (when given) makes it a link that looks the same, for a key that opens a page; given
  // `disabled` too it is a disabled button, as a link can't be disabled. Any other attribute
  // (aria-expanded, onkeydown) and an {@attach} go to the button or link.
  // No outer margin: the container spaces keys (a grid with `gap` is Chrome 69 safe). In a grid
  // cell or a flex column it stretches; otherwise it is as wide as its label.
  // The button stays a block: Chrome before 83 can't make a <button> a flex container. A button
  // centres its content anyway; the inner .legend lines up an icon and text inside it. A link
  // doesn't centre, so it is the flex container itself.
  // `type`: 'button', or 'submit' for the key that sends a form (Enter in its fields does too).
  // `aria-disabled` true: a key that is off but keeps its focus (a busy SAVE) looks off as a
  // disabled one does; it still takes clicks, so its owner ignores them meanwhile.
  // `led`: 'amber' | 'green' | 'red' | null; `size`: 'md' | 'sm'.
  // A row short of room may set `--key-spacing` (inherited) on itself: an md key's letter-spacing
  // (0.12em unless set), as the display's key row does on a phone.
  // `icon` (when given) names its symbol (icons.js), shown instead of the legend while this device
  // has ICON KEYS on (lib/prefs.svelte.js): a key whose legend is data (a room, a day) has none.
  // The words stay in the key, unseen but read out (visually hidden), so unless `label` names it
  // they do, as words on its face would: from its first render, as they change (CONNECT to
  // RECONNECT), and for whatever a key names (a tab names its panel). Its hover text (unless
  // `title` gives one) is the label or the words, read as they change.
  import { prefs } from '../lib/prefs.svelte.js'
  import Icon from './Icon.svelte'
  import Led from './Led.svelte'

  let {
    lit = false,
    led = null,
    pressed = undefined,
    current = undefined,
    label = undefined,
    disabled = false,
    onclick,
    title,
    size = 'md',
    href = undefined,
    type = 'button',
    icon = undefined,
    children,
    'aria-disabled': ariaDisabled = undefined,
    ...rest
  } = $props()

  const off = $derived(ariaDisabled === true || ariaDisabled === 'true')
  const iconic = $derived(Boolean(icon) && prefs.iconKeys)
  let words = $state('') // the legend's words, while the symbol shows: for the hover text
  const hover = $derived(title ?? (iconic ? (label ?? (words || undefined)) : undefined))

  /** An attachment: keeps `words` the hidden legend's text, as it changes. */
  function read(node) {
    const update = () => (words = node.textContent.replace(/\s+/g, ' ').trim())
    update()
    const observer = new MutationObserver(update)
    observer.observe(node, { childList: true, characterData: true, subtree: true })
    return () => observer.disconnect()
  }
</script>

<!-- No whitespace between the parts: the key's text is its legend alone. -->
{#snippet face()}{#if iconic}<span class="legend"><Icon name={icon} /></span><span
      class="words"
      {@attach read}>{@render children?.()}</span
    >{:else}<span class="legend">{@render children?.()}</span>{/if}{#if led}<span
      class="lamp"
      class:corner={iconic}><Led color={led} on={lit} /></span
    >{/if}{/snippet}

{#if href && !disabled}
  <a
    {...rest}
    class="key link"
    class:sm={size === 'sm'}
    class:icon={iconic}
    class:off
    {href}
    aria-disabled={ariaDisabled}
    aria-current={current}
    aria-label={label}
    {onclick}
    title={hover}>{@render face()}</a
  >
{:else}
  <button
    {...rest}
    class="key"
    class:sm={size === 'sm'}
    class:icon={iconic}
    class:off
    {type}
    aria-disabled={ariaDisabled}
    aria-pressed={pressed}
    aria-current={current}
    aria-label={label}
    {disabled}
    {onclick}
    title={hover}>{@render face()}</button
  >
{/if}

<style>
  /* The face is --panel-1 under a top sheen; the black drop under it is the key's travel. */
  .key {
    position: relative;
    display: inline-block;
    min-width: 44px;
    min-height: 44px;
    padding: 0 12px;
    border: 0;
    border-radius: 4px;
    background-color: var(--panel-1);
    background-image: linear-gradient(rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0));
    box-shadow:
      0 2px 0 #000,
      inset 0 1px 0 rgba(255, 255, 255, 0.12);
    color: var(--text);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: var(--key-spacing, 0.12em);
    line-height: 1.1;
    text-align: center;
    text-decoration: none;
    text-transform: uppercase;
    vertical-align: middle;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }

  /* A link: it centres its legend itself (a link may be a flex container in Chrome 69). */
  .link {
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }

  .key.sm {
    padding: 0 8px;
    font-size: 11px;
    letter-spacing: 0.08em;
  }

  /* A symbol: 24 px, with room for it in a key 44 px wide. */
  .key.icon {
    padding: 0 10px;
  }

  /* Pressed, and latched down while aria-pressed is true. */
  .key:active,
  .key[aria-pressed='true'] {
    transform: translateY(1px);
    box-shadow:
      0 1px 0 #000,
      inset 0 1px 0 rgba(255, 255, 255, 0.12);
  }

  .key:disabled {
    opacity: 0.4;
    cursor: default;
    transform: none;
  }

  /* aria-disabled: off as disabled is, and no travel when pressed. */
  .key.off,
  .key.off:active {
    opacity: 0.4;
    cursor: default;
    transform: none;
    box-shadow:
      0 2px 0 #000,
      inset 0 1px 0 rgba(255, 255, 255, 0.12);
  }

  .legend {
    display: flex;
    align-items: center;
    justify-content: center;
  }

  /* An icon key's words: read out, not seen; at its middle, inside the symbol's box. */
  .words {
    position: absolute;
    top: 50%;
    left: 50%;
    width: 1px;
    height: 1px;
    margin: -1px;
    padding: 0;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
    border: 0;
  }

  .lamp {
    position: absolute;
    top: 5px;
    right: 6px;
    line-height: 0;
  }

  /* Over a symbol, further into its corner. A symbol is centred, as in every key, so a row lines
     up; in a key 44 px wide its drawing starts 11 px down, and the lamp (3 to 9 px down) stays
     2 px above it. */
  .lamp.corner {
    top: 3px;
    right: 4px;
  }
</style>
