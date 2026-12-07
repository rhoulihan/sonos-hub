<script>
  // Picker › Spotify: the owner's Spotify library, and a search, to play on the group `coord`
  // leads. `room` is that group's coordinator, named when something is queued.
  //
  // Each list is read the first time it is opened (a cold Recent asks Spotify about every
  // playlist and album in it, which takes seconds), a page of 50 at a time with Load more.
  // A tap on a tile plays it in place of the queue, then goes back to Rooms. The tile's ⋯ button
  // opens Play now, Play next and Add to queue over the tile: a button, not a hover or a long
  // press, so a phone and a TV remote reach it alike. The menu closes on ⋯ again, Escape, a tap
  // outside the tile, focus leaving the tile, or another sub-tab. Queueing stays here and says
  // so.
  // A tile ignores taps while its request runs; while a play runs, every tile does (the first
  // tap wins, as on the other tabs), since the page is about to go.
  //
  // Signed out of Spotify, or Spotify not set up on the hub: a pointer to Settings in place of
  // the lists, whichever request finds it out.
  import { onDestroy, onMount } from 'svelte'
  import * as api from '../lib/api.js'
  import { ApiError } from '../lib/api.js'
  import { errorText } from '../lib/format.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Art from './Art.svelte'
  import LoadError from './LoadError.svelte'

  let { coord, room } = $props()

  const LISTS = [
    { id: 'recent', label: 'Recent', empty: 'Nothing played on Spotify lately.' },
    { id: 'playlists', label: 'Playlists', empty: 'No playlists in your Spotify library.' },
    { id: 'albums', label: 'Albums', empty: 'No saved albums in your Spotify library.' },
    { id: 'liked', label: 'Liked', empty: 'No liked songs yet.' },
  ]
  const VIEWS = [...LISTS, { id: 'search', label: 'Search' }]
  // Liked Songs has no URI: the hub plays its newest songs for 'liked'.
  const LIKED_SONGS = { uri: 'liked', title: 'Play Liked Songs', subtitle: null, art_url: null }
  // The ⋯ menu: what a tap does, then the two ways to queue.
  const CHOICES = [
    { label: 'Play now', mode: 'replace' },
    { label: 'Play next', mode: 'next' },
    { label: 'Add to queue', mode: 'end' },
  ]
  const SECTIONS = [
    { id: 'tracks', label: 'Songs' },
    { id: 'albums', label: 'Albums' },
    { id: 'playlists', label: 'Playlists' },
  ]
  const SEARCH_DELAY_MS = 300 // after the last keystroke
  const SEARCH_MIN = 2 // characters, spaces aside
  const SIGNED_OUT = ['spotify_not_connected', 'spotify_not_configured']

  // A reply that ends after the page has gone is only reported: nothing navigates or focuses.
  const mounted = trackMounted()

  let view = $state('recent')
  let signedOut = $state(null) // the hub's code, once a reply says Spotify can't be used
  // List id -> {items, next (offset of the next page, null after the last), loading, loaded,
  // failed (why the last read failed)}, once the list has been opened.
  let lists = $state({})
  let busy = $state({}) // URI -> true while a request to play or queue it runs
  let leaving = false // a play runs: the page goes once it is done
  let menu = $state(null) // `${where}:${uri}` of the tile whose ⋯ menu is open
  const cells = {} // `${where}:${uri}` -> that tile's <li>
  const dots = {} // `${where}:${uri}` -> that tile's ⋯ button

  /** True when `error` says Spotify can't be used until Settings: the lists give way to that. */
  function signsOut(error) {
    if (!(error instanceof ApiError) || !SIGNED_OUT.includes(error.error)) return false
    signedOut = error.error
    return true
  }

  // -- lists ---------------------------------------------------------------

  function open(id) {
    view = id
    menu = null // its tile is hidden now
    if (id !== 'search' && !lists[id]) load(id)
  }

  /** `items` less any whose URI is in `seen` or came earlier (a repeat breaks a keyed each). */
  function unseen(items, seen = new Set()) {
    const out = []
    for (const item of items) {
      if (seen.has(item.uri)) continue
      seen.add(item.uri)
      out.push(item)
    }
    return out
  }

  onMount(() => open(view))

  /** Read the list's next page (its first, at first) and add the items not shown yet. */
  async function load(id) {
    lists[id] ??= { items: [], next: 0, loading: false, loaded: false, failed: '' }
    const list = lists[id]
    if (list.loading || list.next === null) return
    list.loading = true
    list.failed = ''
    try {
      const page = await api.getSpotifyList(id, list.next)
      // An item may come twice when the library changes between pages.
      list.items.push(...unseen(page.items, new Set(list.items.map((item) => item.uri))))
      list.next = page.next_offset
      list.loaded = true
    } catch (error) {
      if (!signsOut(error)) list.failed = errorText(error)
    } finally {
      list.loading = false
    }
  }

  // -- search --------------------------------------------------------------

  let wanted = $state('') // the box, trimmed
  let searching = $state(false)
  let found = $state(null) // {q, tracks, albums, playlists}: the newest search's results
  let searchFailed = $state('')
  let asked = 0 // searches begun or dropped: a reply to an older one is ignored
  let timer

  onDestroy(() => clearTimeout(timer))

  function typed(value) {
    clearTimeout(timer)
    asked += 1 // whatever is on its way is for older words
    wanted = value.trim()
    searchFailed = ''
    searching = wanted.length >= SEARCH_MIN // from the first keystroke: it is on its way
    if (!searching) {
      found = null
      return
    }
    timer = setTimeout(() => search(wanted), SEARCH_DELAY_MS)
  }

  function submit(event) {
    event.preventDefault()
    clearTimeout(timer)
    if (wanted.length >= SEARCH_MIN) search(wanted)
  }

  async function search(q) {
    const mine = ++asked
    searching = true
    searchFailed = ''
    try {
      const reply = await api.searchSpotify(q)
      if (mine !== asked) return
      found = { q }
      for (const { id } of SECTIONS) found[id] = unseen(reply[id] ?? [])
    } catch (error) {
      if (mine === asked && !signsOut(error)) searchFailed = errorText(error)
    } finally {
      if (mine === asked) searching = false
    }
  }

  // The newest results by kind, leaving out a kind with none.
  const sections = $derived(
    SECTIONS.map((s) => ({ ...s, items: found?.[s.id] ?? [] })).filter((s) => s.items.length),
  )

  // -- playing -------------------------------------------------------------

  /**
   * Play `item` on the group: 'replace' (in place of the queue, then back to Rooms), or queue it
   * 'next' or at the 'end' (and say so).
   */
  async function start(item, mode) {
    if (leaving || busy[item.uri]) return
    busy[item.uri] = true
    const queueing = mode !== 'replace'
    if (!queueing) leaving = true
    const where = room // as it is now: the group may change before the reply
    try {
      await api.playSpotify(coord, item.uri, mode)
      // Liked Songs is queued after the hub answers, a song at a time.
      if (queueing && item.uri === 'liked') toast.show(`Adding Liked Songs to ${where}'s queue`)
      else if (queueing) toast.show(`Added to ${where}'s queue`)
      else if (mounted()) location.hash = '#/' // not if the user went elsewhere meanwhile
    } catch (error) {
      toast.report(error)
      signsOut(error)
    } finally {
      busy[item.uri] = false
      if (!queueing) leaving = false
    }
  }

  function toggle(key, item) {
    if (menu === key) close()
    else if (!leaving && !busy[item.uri]) menu = key
  }

  /** Close the open menu; its ⋯ button takes focus. */
  function close() {
    const key = menu
    menu = null
    dots[key]?.focus()
  }

  function choose(item, mode) {
    close()
    start(item, mode)
  }

  // While a menu is open: Escape closes it wherever focus is, and a tap (or the start of a
  // scroll) outside its tile closes it, leaving focus to whatever was tapped.
  $effect(() => {
    if (!menu) return
    const key = menu
    const tap = (event) => {
      if (!cells[key]?.contains(event.target)) menu = null
    }
    const escape = (event) => {
      if (event.key === 'Escape') close()
    }
    document.addEventListener('pointerdown', tap, true)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', tap, true)
      document.removeEventListener('keydown', escape)
    }
  })

  /** Focus moving on from a tile (Tab past it) closes its menu; focus lost to nowhere doesn't. */
  function blurred(key, event) {
    const to = event.relatedTarget
    if (menu === key && to && !event.currentTarget.contains(to)) menu = null
  }

  const focus = (node) => node.focus() // an attachment: as the menu is drawn
</script>

{#snippet tiles(where, items)}
  <ul class="tiles">
    {#each items as item, i (item.uri)}
      {@const key = `${where}:${item.uri}`}
      {@const menuId = `spotify-menu-${where}-${i}`}
      <li class="cell" bind:this={cells[key]} onfocusout={(event) => blurred(key, event)}>
        <button
          class="tile"
          type="button"
          aria-busy={!!busy[item.uri]}
          onclick={() => start(item, 'replace')}
        >
          <span class="tile-art">
            <Art src={item.art_url} glyph={item.uri === 'liked' ? 'heart' : 'note'} />
            {#if busy[item.uri]}<span class="spinner tile-spinner" aria-hidden="true"></span>{/if}
          </span>
          <span class="tile-title">{item.title}</span>
          <span class="tile-sub">{item.subtitle ?? ''}</span>
        </button>
        {#if menu === key}
          <div class="menu" id={menuId} role="group" aria-label={item.title}>
            {#each CHOICES as choice, c (choice.mode)}
              <button
                class="choice"
                type="button"
                {@attach c === 0 && focus}
                onclick={() => choose(item, choice.mode)}
              >
                {choice.label}
              </button>
            {/each}
          </div>
        {/if}
        <button
          class="dots"
          type="button"
          aria-label="More options for {item.title}"
          aria-expanded={menu === key}
          aria-controls={menu === key ? menuId : undefined}
          bind:this={dots[key]}
          onclick={() => toggle(key, item)}
        >
          <span aria-hidden="true">{menu === key ? '✕' : '⋯'}</span>
        </button>
      </li>
    {/each}
  </ul>
{/snippet}

{#if signedOut === 'spotify_not_configured'}
  <p class="note">
    Spotify isn't set up on the hub. <a href="#/settings">Settings</a> says what it needs.
  </p>
{:else if signedOut}
  <p class="note">
    Spotify isn't connected.
    <a href="#/settings">Connect it in Settings</a> to play your music here.
  </p>
{:else}
  <div class="views" role="tablist" aria-label="Spotify">
    {#each VIEWS as v (v.id)}
      <button
        class="view"
        type="button"
        role="tab"
        id="spotify-tab-{v.id}"
        aria-controls="spotify-panel-{v.id}"
        aria-selected={view === v.id}
        onclick={() => open(v.id)}
      >
        {v.label}
      </button>
    {/each}
  </div>

  {#each LISTS as l (l.id)}
    <div
      class="panel"
      role="tabpanel"
      id="spotify-panel-{l.id}"
      aria-labelledby="spotify-tab-{l.id}"
      hidden={view !== l.id}
    >
      {#if lists[l.id]}
        {@const list = lists[l.id]}
        {#if !list.loaded}
          {#if list.failed}
            <LoadError text={list.failed} onretry={() => load(l.id)} />
          {:else}
            <p class="note">Loading…</p>
          {/if}
        {:else if list.items.length === 0}
          <p class="note">{l.empty}</p>
        {:else}
          {@render tiles(l.id, l.id === 'liked' ? [LIKED_SONGS, ...list.items] : list.items)}
          {#if list.failed}
            <LoadError text={list.failed} onretry={() => load(l.id)} />
          {:else if list.next !== null}
            <button
              class="load-more"
              type="button"
              aria-busy={list.loading}
              onclick={() => load(l.id)}
            >
              {#if list.loading}<span class="spinner" aria-hidden="true"></span>{/if}
              Load more
            </button>
          {/if}
        {/if}
      {/if}
    </div>
  {/each}

  <div
    class="panel"
    role="tabpanel"
    id="spotify-panel-search"
    aria-labelledby="spotify-tab-search"
    hidden={view !== 'search'}
  >
    <form class="search" role="search" onsubmit={submit}>
      <label class="label" for="spotify-search">Search Spotify</label>
      <input
        class="input"
        id="spotify-search"
        type="search"
        maxlength="100"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
        enterkeyhint="search"
        oninput={(event) => typed(event.currentTarget.value)}
      />
    </form>

    {#if searchFailed}
      <LoadError text={searchFailed} onretry={() => search(wanted)} />
    {:else}
      {#if searching}<p class="note">Searching…</p>{/if}
      {#if found}
        {#each sections as section (section.id)}
          <section class="section">
            <h2 class="section-title">{section.label}</h2>
            {@render tiles(`search-${section.id}`, section.items)}
          </section>
        {:else}
          {#if !searching}<p class="note">Nothing found for “{found.q}”.</p>{/if}
        {/each}
      {:else if wanted.length > 0 && wanted.length < SEARCH_MIN}
        <p class="note">Type at least 2 characters.</p>
      {/if}
    {/if}
  </div>
{/if}

<style>
  .note {
    color: var(--muted);
  }

  /* Wraps on a narrow phone: items keep apart with margins (no flexbox gap before Chrome 84). */
  .views {
    display: flex;
    flex-wrap: wrap;
    margin-bottom: 8px;
  }

  .view {
    min-height: 44px;
    margin: 0 8px 8px 0;
    padding: 0 16px;
    border: 1px solid var(--border);
    border-radius: 22px;
    background: transparent;
    color: var(--text);
    font-weight: 500;
    cursor: pointer;
  }

  .view[aria-selected='true'] {
    border-color: var(--accent);
    background: var(--accent);
    color: var(--accent-text);
  }

  .tiles {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
    grid-gap: 12px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  /* Holds the tile, its ⋯ button (in the tile's bottom right corner) and the menu over it. */
  .cell {
    position: relative;
    min-width: 0;
  }

  .tile {
    display: block;
    width: 100%;
    padding: 8px 8px 0;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    color: var(--text);
    text-align: left;
    cursor: pointer;
  }

  .tile[aria-busy='true'] {
    opacity: 0.6;
    cursor: progress;
  }

  /* A square for the art: padding-top is a share of its width (aspect-ratio is Chrome 88+). */
  .tile-art {
    display: block;
    position: relative;
    padding-top: 100%;
  }

  /* Two lines high, so the tiles in a row line up. */
  .tile-title {
    display: -webkit-box;
    height: 2.6em;
    margin-top: 8px;
    overflow: hidden;
    font-weight: 600;
    line-height: 1.3;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
  }

  /* The tile's last row, as high as the ⋯ button beside it on the right. */
  .tile-sub {
    display: block;
    height: 44px;
    padding-right: 36px;
    overflow: hidden;
    color: var(--muted);
    font-size: 0.9rem;
    line-height: 44px;
    white-space: nowrap;
    text-overflow: ellipsis;
  }

  .dots {
    position: absolute;
    right: 0;
    bottom: 0;
    width: 44px;
    height: 44px;
    padding: 0;
    border: none;
    border-radius: var(--radius);
    background: transparent;
    color: var(--text);
    font-size: 1.25rem;
    font-weight: 700;
    line-height: 44px;
    cursor: pointer;
  }

  .dots[aria-expanded='true'] {
    font-size: 1rem;
  }

  /* Over the tile, above its ⋯ button (which then reads ✕ and closes it). */
  .menu {
    position: absolute;
    top: 0;
    right: 0;
    bottom: 44px;
    left: 0;
    z-index: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    padding: 4px 8px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2);
  }

  .choice {
    flex-shrink: 0;
    min-height: 44px;
    margin: 2px 0;
    padding: 0 8px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg);
    color: var(--text);
    font-weight: 500;
    cursor: pointer;
  }

  .load-more {
    display: block;
    min-height: 44px;
    margin: 16px auto 0;
    padding: 0 24px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: transparent;
    color: var(--text);
    font-weight: 500;
    cursor: pointer;
  }

  .load-more[aria-busy='true'] {
    opacity: 0.6;
    cursor: progress;
  }

  .spinner {
    display: inline-block;
    width: 16px;
    height: 16px;
    margin-right: 8px;
    border: 2px solid currentColor;
    border-right-color: transparent;
    border-radius: 50%;
    vertical-align: -2px;
    animation: spin 0.8s linear infinite;
  }

  /* Over the art of a tile whose request runs (a playlist can take seconds to queue). */
  .spinner.tile-spinner {
    position: absolute;
    top: 50%;
    left: 50%;
    width: 32px;
    height: 32px;
    margin: -16px 0 0 -16px;
    border-width: 3px;
    color: var(--text);
  }

  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .spinner {
      animation-duration: 3s;
    }
  }

  .search {
    max-width: 480px;
    margin-bottom: 16px;
  }

  .label {
    display: block;
    margin-bottom: 4px;
    font-weight: 500;
  }

  .input {
    display: block;
    width: 100%;
    min-height: 44px;
    padding: 8px 12px;
    border: 1px solid var(--muted);
    border-radius: 10px;
    background: var(--bg);
    color: var(--text);
    font: inherit;
    font-size: 16px; /* smaller zooms the page in on iOS */
  }

  .section {
    margin-bottom: 24px;
  }

  .section-title {
    margin: 0 0 8px;
    font-size: 1.1rem;
  }
</style>
