<script>
  // The app shell, a console: the display pinned on top; the page under it; and the selector keys
  // ROOMS / MUSIC / QUEUE / SETUP, in a bar along the bottom on phones and a column at the right
  // from 900 px wide. MUSIC and QUEUE open the group the display shows.
  import { onDestroy, tick } from 'svelte'
  import Key from './kit/Key.svelte'
  import { shownFocus } from './lib/focus.js'
  import { focus } from './lib/focus.svelte.js'
  import { createLive } from './lib/live.svelte.js'
  import { parseRoute } from './lib/route.js'
  import Display from './routes/Display.svelte'
  import Picker from './routes/Picker.svelte'
  import Queue from './routes/Queue.svelte'
  import Rooms from './routes/Rooms.svelte'
  import Settings from './routes/Settings.svelte'

  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  const live = createLive({ url: `${scheme}://${location.host}/ws` })

  // The clock the display's choice of group runs by: the 20 s rotation and the 3 min hold.
  let nowMs = $state(Date.now())
  const ticking = setInterval(() => (nowMs = Date.now()), 1000)
  onDestroy(() => {
    clearInterval(ticking)
    live.close()
  })

  let route = $state(parseRoute(location.hash))
  // The selector key a route belongs to.
  const KEYS = { pick: 'music', queue: 'queue', settings: 'setup' }
  const selected = $derived(KEYS[route.name] ?? 'rooms')

  // The group the display shows, and whether it is pinned there (by the page or a touch).
  const showing = $derived(
    shownFocus({
      groups: live.state?.groups,
      routeCoord: route.coord ?? null,
      touched: focus.touched,
      nowMs,
      isTV: focus.isTV,
    }),
  )
  const shown = $derived(showing.coord)

  let main

  // A new page puts focus on its heading (each page's h1 has tabindex="-1"), so a screen reader
  // or a keyboard starts from the top of it, not from what was focused on the page before.
  async function navigate() {
    route = parseRoute(location.hash)
    await tick()
    main.querySelector('h1')?.focus()
  }

  const go = (hash) => (location.hash = hash)
  const groupPage = (page) => go(`#/${page}/${encodeURIComponent(shown)}`)
  const current = (key) => (selected === key ? 'page' : undefined)
</script>

<svelte:window onhashchange={navigate} />

<div class="shell">
  <Display {live} {shown} pinned={showing.pinned} />

  <main bind:this={main}>
    <!-- Keyed: another group's page is a new page, read afresh (e.g. its queue). -->
    {#if route.name === 'pick'}
      {#key route.coord}<Picker {live} coord={route.coord} />{/key}
    {:else if route.name === 'queue'}
      {#key route.coord}<Queue {live} coord={route.coord} />{/key}
    {:else if route.name === 'settings'}
      <Settings {live} />
    {:else}
      <Rooms {live} {shown} />
    {/if}
  </main>

  <nav class="selector" aria-label="Pages">
    <Key led="amber" lit={selected === 'rooms'} current={current('rooms')} onclick={() => go('#/')}>
      Rooms
    </Key>
    <Key
      led="amber"
      lit={selected === 'music'}
      current={current('music')}
      disabled={!shown}
      onclick={() => groupPage('pick')}
    >
      Music
    </Key>
    <Key
      led="amber"
      lit={selected === 'queue'}
      current={current('queue')}
      disabled={!shown}
      onclick={() => groupPage('queue')}
    >
      Queue
    </Key>
    <Key
      led="amber"
      lit={selected === 'setup'}
      current={current('setup')}
      onclick={() => go('#/settings')}
    >
      Setup
    </Key>
  </nav>
</div>

<style>
  .shell {
    max-width: 1280px;
    margin: 0 auto;
  }

  main {
    padding: 16px 16px calc(var(--nav-height) + 16px + env(safe-area-inset-bottom));
  }

  /* Phones: a bar of four keys fixed along the bottom. */
  .selector {
    position: fixed;
    right: 0;
    bottom: 0;
    left: 0;
    z-index: 3;
    display: grid;
    grid-template-columns: 1fr 1fr 1fr 1fr;
    grid-gap: 6px;
    padding: 6px 8px calc(6px + env(safe-area-inset-bottom));
    background-image: linear-gradient(180deg, var(--panel-1), var(--panel-0));
    box-shadow:
      0 -1px 0 #000,
      inset 0 1px 0 rgba(255, 255, 255, 0.08);
  }

  /* From 900 px: the console. The keys stack in a 140 px column at the right, beside the display
     and the page, and stay in view as the page scrolls. */
  @media (min-width: 900px) {
    .shell {
      display: grid;
      grid-template-columns: minmax(0, 1fr) 140px;
      grid-template-rows: auto 1fr;
      align-items: start;
    }

    main {
      padding-bottom: 24px;
    }

    .selector {
      position: sticky;
      top: 0;
      grid-column: 2;
      grid-row: 1 / span 2;
      grid-template-columns: 1fr;
      grid-gap: 8px;
      margin: 8px 8px 0 0;
      padding: 10px;
      border-radius: 6px;
      box-shadow:
        inset 0 1px 0 rgba(255, 255, 255, 0.12),
        0 10px 24px rgba(0, 0, 0, 0.45);
    }
  }
</style>
