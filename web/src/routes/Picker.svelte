<script>
  // What to play on the group `coord` leads, as a rack unit, the source selector: keys for
  // Spotify (SpotifyTab, read only once its key is pressed), the group's Sonos Favorites and the
  // hub's radio stations, each with an amber LED lit while its list shows. A list is rows on a
  // panel; a tap on one plays it on the group and goes back to Rooms.
  //
  // While the page is open the display carries its context: the source, the rooms it plays to,
  // and the list with how many it holds ('SOURCE: SPOTIFY', 'TO ▶ KITCHEN+DEN',
  // 'RECENT · 4 ITEMS'; Faves and Radio have no sub-list: '2 FAVORITES'). Cleared on leaving.
  import { onDestroy, onMount } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Rack from '../kit/Rack.svelte'
  import * as api from '../lib/api.js'
  import { display } from '../lib/display.svelte.js'
  import { errorText, tally } from '../lib/format.js'
  import { groupCard, groupTitle } from '../lib/groups.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Art from './Art.svelte'
  import GroupGate from './GroupGate.svelte'
  import LoadError from './LoadError.svelte'
  import SpotifyTab from './SpotifyTab.svelte'

  let { live, coord } = $props()

  // Each source's rows are {id, title, art}; Spotify's source is a page of its own. `name` is the
  // display's, `noun` what its count counts, `icon` its key's symbol (Spotify's: a generic stream).
  const TABS = [
    { id: 'spotify', label: 'Spotify', name: 'SPOTIFY', icon: 'stream' },
    {
      id: 'favorites',
      label: 'Faves',
      icon: 'star',
      name: 'FAVORITES',
      noun: 'favorite',
      glyph: 'note',
      load: async () =>
        (await api.getFavorites()).map((f) => ({ id: f.id, title: f.title, art: f.art_url })),
      play: (id) => api.playFavorite(coord, id),
    },
    {
      id: 'radio',
      label: 'Radio',
      icon: 'radio',
      name: 'RADIO',
      noun: 'station',
      glyph: 'radio',
      load: async () =>
        (await api.getStations()).map((s) => ({ id: s.id, title: s.name, art: s.logo_url })),
      play: (id) => api.playStation(coord, id),
    },
  ]

  let selected = $state('favorites')
  let rows = $state({}) // tab id -> its rows, once loaded
  let failed = $state({}) // tab id -> why it did not load
  let starting = $state(null) // `${tab}:${item}` of the play under way
  let spotifyOpened = $state(false) // kept once opened, so its lists stay read
  let spotifyLine = $state('') // SpotifyTab's list and count, for the display
  const mounted = trackMounted()

  // ---- The display's context -----------------------------------------------------------------

  const card = $derived(groupCard(live.state, coord))
  // Strings, so a hub update that changes none of them sets nothing.
  const sourceLine = $derived(`SOURCE: ${TABS.find((tab) => tab.id === selected).name}`)
  const roomsLine = $derived(
    card ? `TO ▶ ${card.rooms.map((room) => room.name.toUpperCase()).join('+')}` : '',
  )
  const countLine = $derived.by(() => {
    if (selected === 'spotify') return spotifyLine
    const tab = TABS.find((t) => t.id === selected)
    return rows[tab.id] ? tally(rows[tab.id].length, tab.noun) : ''
  })

  $effect(() => {
    display.setContext(roomsLine ? [sourceLine, roomsLine, countLine].filter(Boolean) : null)
  })
  onDestroy(() => display.setContext(null))

  // ---- Lists and plays -----------------------------------------------------------------------

  async function load(tab) {
    failed[tab.id] = ''
    try {
      rows[tab.id] = await tab.load()
    } catch (error) {
      failed[tab.id] = errorText(error)
    }
  }

  onMount(() => {
    for (const tab of TABS) if (tab.load) load(tab)
  })

  function select(tab) {
    selected = tab.id
    if (tab.id === 'spotify') spotifyOpened = true
  }

  async function start(tab, item) {
    if (starting) return // one at a time: the first tap wins
    starting = `${tab.id}:${item.id}`
    try {
      await tab.play(item.id)
      if (mounted()) location.hash = '#/' // not if the user went elsewhere meanwhile
    } catch (error) {
      toast.report(error)
    } finally {
      starting = null
    }
  }
</script>

<Rack label="Source">
  <h1 class="heading" tabindex="-1">Music</h1>

  <GroupGate state={live.state} {coord}>
    {#snippet children(card)}
      <p class="target">Plays on {groupTitle(card)}</p>

      <div class="sources" role="tablist" aria-label="Sources">
        {#each TABS as tab (tab.id)}
          <Key
            led="amber"
            lit={selected === tab.id}
            role="tab"
            id="tab-{tab.id}"
            aria-controls="panel-{tab.id}"
            aria-selected={selected === tab.id}
            icon={tab.icon}
            onclick={() => select(tab)}
          >
            {tab.label}
          </Key>
        {/each}
      </div>

      {#each TABS as tab (tab.id)}
        <div
          class="source"
          role="tabpanel"
          id="panel-{tab.id}"
          aria-labelledby="tab-{tab.id}"
          hidden={selected !== tab.id}
        >
          {#if tab.id === 'spotify'}
            <!-- The coordinator, first of the group's rooms, has the queue choices go to. -->
            {#if spotifyOpened}
              <SpotifyTab
                {coord}
                room={card.rooms[0].name}
                active={selected === 'spotify'}
                onsummary={(line) => (spotifyLine = line)}
              />
            {/if}
          {:else if failed[tab.id]}
            <LoadError text={failed[tab.id]} onretry={() => load(tab)} />
          {:else if !rows[tab.id]}
            <p class="note">Loading…</p>
          {:else if rows[tab.id].length === 0}
            {#if tab.id === 'radio'}
              <p class="note">
                No radio stations yet. Add one in <a href="#/settings">Settings</a>.
              </p>
            {:else}
              <p class="note">No Sonos favorites yet. Add some in the Sonos app.</p>
            {/if}
          {:else}
            <Panel>
              <ul class="rows">
                {#each rows[tab.id] as item (item.id)}
                  <li class="row">
                    <button
                      class="pick"
                      type="button"
                      aria-busy={starting === `${tab.id}:${item.id}`}
                      onclick={() => start(tab, item)}
                    >
                      <span class="face">
                        <span class="art-box"><Art src={item.art} glyph={tab.glyph} /></span>
                        <span class="row-title">{item.title}</span>
                      </span>
                    </button>
                  </li>
                {/each}
              </ul>
            </Panel>
          {/if}
        </div>
      {/each}
    {/snippet}
  </GroupGate>
</Rack>

<style>
  /* Silkscreened on the faceplate. */
  .heading {
    margin: 0 2px 4px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }

  .target {
    margin: 0 2px 10px;
    color: var(--muted);
  }

  .note {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  /* A source's list, at most --list-width wide, at the rack's left. */
  .source {
    max-width: var(--list-width);
  }

  /* Three keys abreast, as wide as the unit allows up to 480 px. */
  .sources {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    grid-gap: 6px;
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

  /* The whole row is the button. It stays a block: Chrome before 83 can't make a <button> a flex
     container, so the .face inside it lines up the art and the title. */
  .pick {
    display: block;
    width: 100%;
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

  /* The whole title, as real text: it wraps rather than cuts. */
  .row-title {
    min-width: 0;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 17px;
    font-weight: 600;
    letter-spacing: 0.02em;
    line-height: 1.2;
    overflow-wrap: break-word;
    word-wrap: break-word;
  }
</style>
