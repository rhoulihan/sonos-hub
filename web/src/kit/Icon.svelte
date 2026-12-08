<script>
  // A key's symbol (ICON KEYS): `name`, one of icons.js, as a 24 px line drawing in the text's
  // colour. Decoration only: the key's words name it (visually hidden text, or its label). 'busy' turns, as the
  // spinners do (slowly under reduced motion).
  import { ICONS } from './icons.js'

  let { name } = $props()

  const paths = $derived(ICONS[name] ?? [])
</script>

<svg
  class="icon"
  class:spin={name === 'busy'}
  viewBox="0 0 24 24"
  width="24"
  height="24"
  fill="none"
  stroke="currentColor"
  stroke-width="2"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
  focusable="false"
  >{#each paths as d, i (i)}<path {d} />{/each}</svg
>

<style>
  .icon {
    display: block;
  }

  .icon.spin {
    animation: spin 0.8s linear infinite;
  }

  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .icon.spin {
      animation-duration: 3s;
    }
  }
</style>
