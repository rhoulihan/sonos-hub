<script>
  import { onDestroy, tick } from 'svelte'
  import { createLive } from './lib/live.svelte.js'
  import { parseRoute } from './lib/route.js'
  import Picker from './routes/Picker.svelte'
  import Queue from './routes/Queue.svelte'
  import Rooms from './routes/Rooms.svelte'
  import Settings from './routes/Settings.svelte'
  import Toast from './routes/Toast.svelte'

  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  const live = createLive({ url: `${scheme}://${location.host}/ws` })
  onDestroy(() => live.close())

  let route = $state(parseRoute(location.hash))
  // The nav tab a route belongs to: Picker and Queue are reached from Rooms.
  const tab = $derived(route.name === 'settings' ? 'settings' : 'rooms')

  let main

  // A new page puts focus on its heading (each page's h1 has tabindex="-1"), so a screen reader
  // or a keyboard starts from the top of it, not from what was focused on the page before.
  async function navigate() {
    route = parseRoute(location.hash)
    await tick()
    main.querySelector('h1')?.focus()
  }
</script>

<svelte:window onhashchange={navigate} />

{#if live.reconnecting}
  <div class="banner" role="status">Reconnecting…</div>
{/if}

<main bind:this={main}>
  <!-- Keyed: another group's page is a new page, read afresh (e.g. its queue). -->
  {#if route.name === 'pick'}
    {#key route.coord}<Picker {live} coord={route.coord} />{/key}
  {:else if route.name === 'queue'}
    {#key route.coord}<Queue {live} coord={route.coord} />{/key}
  {:else if route.name === 'settings'}
    <Settings {live} />
  {:else}
    <Rooms {live} />
  {/if}
</main>

<nav>
  <a class="tab" href="#/" aria-current={tab === 'rooms' ? 'page' : undefined}>Rooms</a>
  <a class="tab" href="#/settings" aria-current={tab === 'settings' ? 'page' : undefined}>Settings</a>
</nav>

<!-- One for the app: a request may fail after its page has gone, and that is still news. -->
<Toast />

<style>
  .banner {
    position: sticky;
    top: 0;
    z-index: 2;
    padding: 8px 16px;
    background: var(--warn-bg);
    color: var(--warn-text);
    text-align: center;
    font-size: 0.9rem;
  }

  main {
    max-width: 1100px;
    margin: 0 auto;
    padding: 16px 16px calc(var(--nav-height) + 16px + env(safe-area-inset-bottom));
  }

  nav {
    position: fixed;
    right: 0;
    bottom: 0;
    left: 0;
    z-index: 1;
    display: grid;
    grid-template-columns: 1fr 1fr;
    padding-bottom: env(safe-area-inset-bottom);
    background: var(--surface);
    border-top: 1px solid var(--border);
  }

  .tab {
    display: flex;
    align-items: center;
    justify-content: center;
    height: var(--nav-height);
    color: var(--muted);
    text-decoration: none;
    font-weight: 500;
  }

  .tab[aria-current='page'] {
    color: var(--accent);
  }
</style>
