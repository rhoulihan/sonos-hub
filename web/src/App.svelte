<script>
  // The app shell, a console: the display pinned on top, and the page under it. The selector keys
  // ROOMS / MUSIC / QUEUE / SETUP lead the display's key row (Display lays it out; they are ours),
  // left of DISP and TAP, at every width. MUSIC and QUEUE open the group the display shows.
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

<!-- The selector keys, for the display's key row. -->
{#snippet selector()}
  <Key
    led="amber"
    lit={selected === 'rooms'}
    current={current('rooms')}
    icon="rooms"
    onclick={() => go('#/')}
  >
    Rooms
  </Key>
  <Key
    led="amber"
    lit={selected === 'music'}
    current={current('music')}
    icon="music"
    disabled={!shown}
    onclick={() => groupPage('pick')}
  >
    Music
  </Key>
  <Key
    led="amber"
    lit={selected === 'queue'}
    current={current('queue')}
    icon="queue"
    disabled={!shown}
    onclick={() => groupPage('queue')}
  >
    Queue
  </Key>
  <Key
    led="amber"
    lit={selected === 'setup'}
    current={current('setup')}
    icon="setup"
    onclick={() => go('#/settings')}
  >
    Setup
  </Key>
{/snippet}

<div class="shell">
  <Display {live} {shown} pinned={showing.pinned} {selector} />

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
</div>

<style>
  .shell {
    max-width: 1280px;
    margin: 0 auto;
  }

  main {
    padding: 16px 16px 24px;
    padding: 16px 16px calc(24px + env(safe-area-inset-bottom));
  }
</style>
