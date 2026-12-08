<script>
  // Picker › Spotify: the owner's Spotify library, and a search, to play on the group `coord`
  // leads. `room` is that group's coordinator, named when something is queued. Small keys with
  // green LEDs choose the list: RECENT / LISTS / ALBUMS / LIKED / SEARCH.
  //
  // Each list is read the first time it is opened (a cold Recent asks Spotify about every
  // playlist and album in it, which takes seconds), a page of 50 at a time with Load more.
  // A list is rows on a panel. A tap on a row plays it in place of the queue, then goes back to
  // Rooms. The row's ⋯ key opens Play now, Play next and Add to queue under the row: a key, not
  // a hover or a long press, so a phone and a TV remote reach it alike. The menu closes on ⋯
  // again, Escape, a tap outside the row, focus leaving the row, or another key. Queueing stays
  // here and says so.
  // A row ignores taps while its request runs; while a play runs, every row does (the first tap
  // wins, as on the other sources), since the page is about to go.
  //
  // SEARCH opens a search form in the display (lib/display.svelte.js), typed into there: a search
  // 300 ms after the last keystroke, of 2 characters or more; Enter (or the display's ENTER)
  // searches at once. The results list here. The form closes on another key, when this source is
  // hidden (`active` false), and with the page; SEARCH opens it again with the words typed.
  //
  // `onsummary(line)` tells the Picker what the display's context says of this source: the list
  // and how many it has ('RECENT · 4 ITEMS', 'LIKED · 50+ SONGS'), or why there is none.
  //
  // Signed out of Spotify, or Spotify not set up on the hub: a pointer to Settings in place of
  // the lists, whichever request finds it out.
  import { onDestroy, onMount, untrack } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import * as api from '../lib/api.js'
  import { ApiError } from '../lib/api.js'
  import { display } from '../lib/display.svelte.js'
  import { errorText, tally } from '../lib/format.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Art from './Art.svelte'
  import LoadError from './LoadError.svelte'

  let { coord, room, active = true, onsummary } = $props()

  // `noun`: what the display's count counts; `icon`: its key's symbol.
  const LISTS = [
    {
      id: 'recent',
      label: 'Recent',
      icon: 'recent',
      noun: 'item',
      empty: 'Nothing played on Spotify lately.',
    },
    {
      id: 'playlists',
      label: 'Lists',
      icon: 'playlist',
      noun: 'playlist',
      empty: 'No playlists in your Spotify library.',
    },
    {
      id: 'albums',
      label: 'Albums',
      icon: 'album',
      noun: 'album',
      empty: 'No saved albums in your Spotify library.',
    },
    { id: 'liked', label: 'Liked', icon: 'heart', noun: 'song', empty: 'No liked songs yet.' },
  ]
  const VIEWS = [...LISTS, { id: 'search', label: 'Search', icon: 'search' }]
  // Liked Songs has no URI: the hub plays its newest songs for 'liked'.
  const LIKED_SONGS = { uri: 'liked', title: 'Play Liked Songs', subtitle: null, art_url: null }
  // The ⋯ menu: what a tap does, then the two ways to queue.
  const CHOICES = [
    { label: 'Play now', mode: 'replace', icon: 'play' },
    { label: 'Play next', mode: 'next', icon: 'play-next' },
    { label: 'Add to queue', mode: 'end', icon: 'queue-add' },
  ]
  const SECTIONS = [
    { id: 'tracks', label: 'Songs' },
    { id: 'albums', label: 'Albums' },
    { id: 'playlists', label: 'Playlists' },
  ]
  const SEARCH_DELAY_MS = 300 // after the last keystroke
  const SEARCH_MIN = 2 // characters, spaces aside
  const SEARCH_MAX = 100 // characters in the box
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
  let menu = $state(null) // `${where}:${uri}` of the row whose ⋯ menu is open
  const cells = {} // `${where}:${uri}` -> that row's <li>
  const dots = {} // `${where}:${uri}` -> that row's ⋯ key

  /**
   * True when `error` says Spotify can't be used until Settings: the lists (and the search form)
   * give way to that.
   */
  function signsOut(error) {
    if (!(error instanceof ApiError) || !SIGNED_OUT.includes(error.error)) return false
    signedOut = error.error
    closeSearch()
    return true
  }

  // -- lists ---------------------------------------------------------------

  /** A key: show its list (read the first time), or open the search form. */
  function open(id) {
    view = id
    menu = null // its row is hidden now
    if (id === 'search') {
      openSearch()
      return
    }
    closeSearch()
    if (!lists[id]) load(id)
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
  let typedText = '' // the box as typed: the form opens again with it
  let searchForm = $state.raw(null) // the search form this tab opened
  let closeForm = null // its close()
  const searchOpen = $derived(searchForm !== null && display.form === searchForm)

  /** The search form, in the display: its field takes focus. */
  function openSearch() {
    closeForm = display.openForm({
      title: 'SEARCH SPOTIFY',
      kind: 'search',
      value: typedText,
      maxLength: SEARCH_MAX,
      onInput: typed,
      onSave: submit,
    })
    searchForm = display.form
  }

  /** Close the search form, if it is still the one open (not one opened elsewhere since). */
  function closeSearch() {
    closeForm?.()
  }

  // Hidden (another source chosen) or gone: the form goes too.
  $effect(() => {
    if (!active) untrack(closeSearch)
  })

  onDestroy(() => {
    clearTimeout(timer)
    closeSearch()
  })

  function typed(value) {
    clearTimeout(timer)
    asked += 1 // whatever is on its way is for older words
    typedText = value
    wanted = value.trim()
    searchFailed = ''
    searching = wanted.length >= SEARCH_MIN // from the first keystroke: it is on its way
    if (!searching) {
      found = null
      return
    }
    timer = setTimeout(() => search(wanted), SEARCH_DELAY_MS)
  }

  /** Enter, or the display's ENTER: search at once. */
  function submit() {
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

  // -- the display's context -------------------------------------------------

  const summary = $derived.by(() => {
    if (signedOut) return signedOut === 'spotify_not_configured' ? 'NOT SET UP' : 'NOT CONNECTED'
    const key = VIEWS.find((v) => v.id === view).label.toUpperCase()
    if (view === 'search') {
      const count = sections.reduce((n, s) => n + s.items.length, 0)
      return found ? `${key} · ${tally(count, 'result')}` : key
    }
    const list = lists[view]
    if (!list?.loaded) return key
    const noun = LISTS.find((l) => l.id === view).noun
    return `${key} · ${tally(list.items.length, noun, list.next !== null)}`
  })

  $effect(() => onsummary?.(summary))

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
      await api.playSpotify(coord, item, mode)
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
  // scroll) outside its row closes it, leaving focus to whatever was tapped.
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

  /** Focus moving on from a row (Tab past it) closes its menu; focus lost to nowhere doesn't. */
  function blurred(key, event) {
    const to = event.relatedTarget
    if (menu === key && to && !event.currentTarget.contains(to)) menu = null
  }

  const focus = (node) => node.focus() // an attachment: as the menu is drawn

  /** An attachment: the ⋯ key of the row `key`, kept to take focus back when its menu closes. */
  const dotsOf = (key) => (node) => {
    dots[key] = node
    return () => {
      if (dots[key] === node) delete dots[key]
    }
  }
</script>

{#snippet rows(where, items)}
  <Panel>
    <ul class="rows">
      {#each items as item, i (item.uri)}
        {@const key = `${where}:${item.uri}`}
        {@const menuId = `spotify-menu-${where}-${i}`}
        <li class="row" bind:this={cells[key]} onfocusout={(event) => blurred(key, event)}>
          <div class="line">
            <!-- A block: Chrome before 83 can't make a <button> a flex container (.face is). -->
            <button
              class="pick"
              type="button"
              aria-busy={!!busy[item.uri]}
              onclick={() => start(item, 'replace')}
            >
              <span class="face">
                <span class="art-box">
                  <Art src={item.art_url} glyph={item.uri === 'liked' ? 'heart' : 'note'} />
                  {#if busy[item.uri]}<span class="spinner art-spinner" aria-hidden="true"
                    ></span>{/if}
                </span>
                <span class="words">
                  <span class="row-title">{item.title}</span>
                  {#if item.subtitle}<span class="row-sub">{item.subtitle}</span>{/if}
                </span>
              </span>
            </button>
            <span class="more">
              <Key
                size="sm"
                label="More options for {item.title}"
                aria-expanded={menu === key}
                aria-controls={menu === key ? menuId : undefined}
                {@attach dotsOf(key)}
                onclick={() => toggle(key, item)}
              >
                <span class="dots" aria-hidden="true">{menu === key ? '✕' : '⋯'}</span>
              </Key>
            </span>
          </div>
          {#if menu === key}
            <div class="menu" id={menuId} role="group" aria-label={item.title}>
              {#each CHOICES as choice, c (choice.mode)}
                <Key
                  size="sm"
                  icon={choice.icon}
                  {@attach c === 0 && focus}
                  onclick={() => choose(item, choice.mode)}
                >
                  {choice.label}
                </Key>
              {/each}
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  </Panel>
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
      <Key
        size="sm"
        led="green"
        lit={view === v.id}
        role="tab"
        id="spotify-tab-{v.id}"
        aria-controls="spotify-panel-{v.id}"
        aria-selected={view === v.id}
        icon={v.icon}
        onclick={() => open(v.id)}
      >
        {v.label}
      </Key>
    {/each}
  </div>

  {#each LISTS as l (l.id)}
    <div
      class="list"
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
          {@render rows(l.id, l.id === 'liked' ? [LIKED_SONGS, ...list.items] : list.items)}
          {#if list.failed}
            <div class="after"><LoadError text={list.failed} onretry={() => load(l.id)} /></div>
          {:else if list.next !== null}
            <div class="after">
              <Key
                aria-busy={list.loading}
                icon={list.loading ? 'busy' : 'more'}
                onclick={() => load(l.id)}
              >
                {#if list.loading}<span class="spinner" aria-hidden="true"></span>{/if}Load more
              </Key>
            </div>
          {/if}
        {/if}
      {/if}
    </div>
  {/each}

  <div
    class="list"
    role="tabpanel"
    id="spotify-panel-search"
    aria-labelledby="spotify-tab-search"
    hidden={view !== 'search'}
  >
    {#if searchFailed}
      <LoadError text={searchFailed} onretry={() => search(wanted)} />
    {:else}
      {#if searching}<p class="note">Searching…</p>{/if}
      {#if found}
        {#each sections as section (section.id)}
          <section class="section">
            <h2 class="section-title">{section.label}</h2>
            {@render rows(`search-${section.id}`, section.items)}
          </section>
        {:else}
          {#if !searching}<p class="note">Nothing found for “{found.q}”.</p>{/if}
        {/each}
      {:else if wanted.length > 0 && wanted.length < SEARCH_MIN}
        <p class="note">Type at least 2 characters.</p>
      {:else if !searchOpen && !searching}
        <p class="note">Choose Search to type what to find, in the display.</p>
      {/if}
    {/if}
  </div>
{/if}

<style>
  .note {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  /* Five small keys abreast, as wide as the unit allows up to 480 px. */
  .views {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    grid-gap: 5px;
    max-width: 480px;
    margin-bottom: 8px;
  }

  .rows {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  /* Rows ruled off in black, with a faint highlight under each rule. */
  .row {
    border-bottom: 1px solid var(--border);
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  .row:last-child {
    border-bottom: 0;
    box-shadow: none;
  }

  /* The row: what plays (the rest of the width), then the ⋯ key. */
  .line {
    display: flex;
    align-items: center;
  }

  .pick {
    display: block;
    flex: 1;
    min-width: 0;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--text);
    text-align: left;
    cursor: pointer;
  }

  .pick[aria-busy='true'] {
    opacity: 0.6;
    cursor: progress;
  }

  .face {
    display: flex;
    align-items: center;
    min-height: 52px;
    padding: 6px 8px;
  }

  .art-box {
    position: relative;
    flex: none;
    width: 40px;
    height: 40px;
    margin-right: 10px;
  }

  /* The whole title and subtitle, as real text: they wrap rather than cut. */
  .words {
    min-width: 0;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    overflow-wrap: break-word;
    word-wrap: break-word;
  }

  .row-title {
    display: block;
    font-size: 17px;
    font-weight: 600;
    letter-spacing: 0.02em;
    line-height: 1.2;
  }

  .row-sub {
    display: block;
    color: var(--muted);
    font-size: 14px;
    font-weight: 500;
    letter-spacing: 0.03em;
    line-height: 1.25;
  }

  .more {
    flex: none;
    margin: 0 8px 0 4px;
  }

  .dots {
    font-size: 16px;
    letter-spacing: 0;
  }

  /* Under its row: three keys abreast. */
  .menu {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    grid-gap: 6px;
    padding: 0 8px 10px 58px;
  }

  .after {
    margin-top: 10px;
    text-align: center;
  }

  .spinner {
    display: inline-block;
    width: 14px;
    height: 14px;
    margin-right: 8px;
    border: 2px solid currentColor;
    border-right-color: transparent;
    border-radius: 50%;
    vertical-align: -2px;
    animation: spin 0.8s linear infinite;
  }

  /* Over the art of a row whose request runs (a playlist can take seconds to queue). */
  .spinner.art-spinner {
    position: absolute;
    top: 50%;
    left: 50%;
    width: 24px;
    height: 24px;
    margin: -12px 0 0 -12px;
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

  .section {
    margin-bottom: 16px;
  }

  /* Silkscreened over its rows. */
  .section-title {
    margin: 0 2px 6px;
    color: var(--muted);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
  }
</style>
