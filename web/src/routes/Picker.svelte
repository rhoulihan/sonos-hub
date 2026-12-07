<script>
  // What to play on the group `coord` leads: its Sonos Favorites, the hub's radio stations, or
  // Spotify (SpotifyTab, read only once its tab is opened). A tap plays the tile on the group and
  // goes back to Rooms.
  import { onMount } from 'svelte'
  import * as api from '../lib/api.js'
  import { errorText } from '../lib/format.js'
  import { groupTitle } from '../lib/groups.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Art from './Art.svelte'
  import GroupGate from './GroupGate.svelte'
  import LoadError from './LoadError.svelte'
  import SpotifyTab from './SpotifyTab.svelte'

  let { live, coord } = $props()

  // Each tab's tiles are {id, title, art}; Spotify's tab is a page of its own.
  const TABS = [
    {
      id: 'favorites',
      label: 'Favorites',
      glyph: 'note',
      load: async () =>
        (await api.getFavorites()).map((f) => ({ id: f.id, title: f.title, art: f.art_url })),
      play: (id) => api.playFavorite(coord, id),
    },
    {
      id: 'radio',
      label: 'Radio',
      glyph: 'radio',
      load: async () =>
        (await api.getStations()).map((s) => ({ id: s.id, title: s.name, art: s.logo_url })),
      play: (id) => api.playStation(coord, id),
    },
    { id: 'spotify', label: 'Spotify' },
  ]

  let selected = $state('favorites')
  let tiles = $state({}) // tab id -> its tiles, once loaded
  let failed = $state({}) // tab id -> why it did not load
  let starting = $state(null) // `${tab}:${tile}` of the play under way
  let spotifyOpened = $state(false) // kept once opened, so its lists stay read
  const mounted = trackMounted()

  async function load(tab) {
    failed[tab.id] = ''
    try {
      tiles[tab.id] = await tab.load()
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

  async function start(tab, tile) {
    if (starting) return // one at a time: the first tap wins
    starting = `${tab.id}:${tile.id}`
    try {
      await tab.play(tile.id)
      if (mounted()) location.hash = '#/' // not if the user went elsewhere meanwhile
    } catch (error) {
      toast.report(error)
    } finally {
      starting = null
    }
  }
</script>

<h1 class="heading" tabindex="-1">Music</h1>

<GroupGate state={live.state} {coord}>
  {#snippet children(card)}
    <p class="target">Plays on {groupTitle(card)}</p>

    <div class="tabs" role="tablist" aria-label="Sources">
      {#each TABS as tab (tab.id)}
        <button
          class="tab"
          type="button"
          role="tab"
          id="tab-{tab.id}"
          aria-controls="panel-{tab.id}"
          aria-selected={selected === tab.id}
          onclick={() => select(tab)}
        >
          {tab.label}
        </button>
      {/each}
    </div>

    {#each TABS as tab (tab.id)}
      <div
        class="panel"
        role="tabpanel"
        id="panel-{tab.id}"
        aria-labelledby="tab-{tab.id}"
        hidden={selected !== tab.id}
      >
        {#if tab.id === 'spotify'}
          <!-- The coordinator, first of the group's rooms, has the queue a choice is added to. -->
          {#if spotifyOpened}<SpotifyTab {coord} room={card.rooms[0].name} />{/if}
        {:else if failed[tab.id]}
          <LoadError text={failed[tab.id]} onretry={() => load(tab)} />
        {:else if !tiles[tab.id]}
          <p class="note">Loading…</p>
        {:else if tiles[tab.id].length === 0}
          {#if tab.id === 'radio'}
            <p class="note">No radio stations yet. Add one in <a href="#/settings">Settings</a>.</p>
          {:else}
            <p class="note">No Sonos favorites yet. Add some in the Sonos app.</p>
          {/if}
        {:else}
          <ul class="tiles">
            {#each tiles[tab.id] as tile (tile.id)}
              <li class="cell">
                <button
                  class="tile"
                  type="button"
                  aria-busy={starting === `${tab.id}:${tile.id}`}
                  onclick={() => start(tab, tile)}
                >
                  <span class="tile-art"><Art src={tile.art} glyph={tab.glyph} /></span>
                  <span class="tile-title">{tile.title}</span>
                </button>
              </li>
            {/each}
          </ul>
        {/if}
      </div>
    {/each}
  {/snippet}
</GroupGate>

<style>
  .heading {
    margin-bottom: 4px;
  }

  .target {
    margin: 0 0 16px;
    color: var(--muted);
  }

  .note {
    color: var(--muted);
  }

  .tabs {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    max-width: 420px;
    margin-bottom: 16px;
    padding: 4px;
    border-radius: 12px;
    background: var(--border);
  }

  .tab {
    min-height: 44px;
    border: none;
    border-radius: 9px;
    background: transparent;
    color: var(--muted);
    font-weight: 600;
    cursor: pointer;
  }

  .tab[aria-selected='true'] {
    background: var(--surface);
    color: var(--text);
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.15);
  }

  .tiles {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
    grid-gap: 12px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .cell {
    min-width: 0;
  }

  .tile {
    display: block;
    width: 100%;
    padding: 8px;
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

  /* A square for the art: padding-top is a share of the width (no aspect-ratio before Chrome 88). */
  .tile-art {
    display: block;
    position: relative;
    padding-top: 100%;
  }

  /* Always two lines high, so the tiles in a row line up (a button centres what it holds). */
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
</style>
