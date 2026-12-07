<script>
  // One group: what it plays, its transport and volume, and each of its rooms. Offline is per
  // room: with the coordinator offline the group's own controls are off (they go to the
  // coordinator), but its other rooms still work. A room no group lists (`card.group` null) only
  // says it's offline.
  import * as api from '../lib/api.js'
  import { nowPlaying } from '../lib/format.js'
  import { groupTitle } from '../lib/groups.js'
  import Art from './Art.svelte'
  import GroupSheet from './GroupSheet.svelte'
  import PlayModes from './PlayModes.svelte'
  import VolumeSlider from './VolumeSlider.svelte'

  let { card, rooms, onerror } = $props()

  const coord = $derived(card.key)
  const group = $derived(card.group)
  const leader = $derived(card.rooms[0]) // the coordinator
  const title = $derived(groupTitle(card))
  const reachable = $derived(leader.online) // group commands go to the coordinator
  const track = $derived(group?.track)
  const lines = $derived(nowPlaying(track))
  // A stream has no next or previous track: the hub would answer 409.
  const radio = $derived(Boolean(track?.station))

  let expanded = $state(false)
  let sheet = $state() // the GroupSheet, while the card has a group

  // Play/pause and mute show what a tap asked for at once, while its request is in flight; once
  // the last one for that button settles, the hub's state wins (as with the volume sliders).
  let intended = $state({}) // 'play' or 'mute:<room uuid>' -> the value asked for
  const inFlight = {} // the same keys -> the latest request
  const playing = $derived(
    intended.play ?? (group?.transport === 'PLAYING' || group?.transport === 'TRANSITIONING'),
  )
  const muted = (room) => intended[`mute:${room.uuid}`] ?? room.muted

  function send(request) {
    request.catch(onerror)
  }

  function optimistic(key, value, request) {
    intended[key] = value
    inFlight[key] = request
    request.catch(onerror).finally(() => {
      if (inFlight[key] !== request) return // a later tap's request is still in flight
      delete inFlight[key]
      delete intended[key]
    })
  }

  function togglePlay() {
    const play = !playing
    optimistic('play', play, play ? api.play(coord) : api.pause(coord))
  }

  function toggleMute(room) {
    const mute = !muted(room)
    optimistic(`mute:${room.uuid}`, mute, api.setMute(room.uuid, mute))
  }
</script>

<article class="card" class:offline={!group} aria-labelledby="card-{coord}">
  <div class="head">
    <h2 class="title" id="card-{coord}">{title}</h2>
    {#if !group && !reachable}<span class="tag">Offline</span>{/if}
  </div>

  {#if !reachable}
    <p class="hint">
      {group ? `${leader.name} isn't responding.` : 'Not responding.'} If it has a new address,
      run Discover in <a href="#/settings">Settings</a>.
    </p>
  {:else if group}
    <div class="now">
      <div class="art-box"><Art src={track?.art_url} /></div>
      <div class="lines">
        <p class="line1">{lines.line1}</p>
        {#if lines.line2}<p class="line2">{lines.line2}</p>{/if}
      </div>
    </div>
  {/if}

  {#if group}
    <div class="transport">
      <button
        class="skip"
        type="button"
        aria-label="Previous track"
        disabled={!reachable || radio}
        onclick={() => send(api.previous(coord))}
      >
        <svg class="glyph" viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
          <path fill="currentColor" d="M6 5h2v14H6zM19 5v14L9 12z" />
        </svg>
      </button>
      <button
        class="play"
        type="button"
        aria-label={playing ? 'Pause' : 'Play'}
        disabled={!reachable}
        onclick={togglePlay}
      >
        <svg class="glyph" viewBox="0 0 24 24" width="32" height="32" aria-hidden="true">
          {#if playing}
            <path fill="currentColor" d="M7 5h4v14H7zM13 5h4v14h-4z" />
          {:else}
            <path fill="currentColor" d="M8 5v14l11-7z" />
          {/if}
        </svg>
      </button>
      <button
        class="skip"
        type="button"
        aria-label="Next track"
        disabled={!reachable || radio}
        onclick={() => send(api.next(coord))}
      >
        <svg class="glyph" viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
          <path fill="currentColor" d="M16 5h2v14h-2zM5 5v14l10-7z" />
        </svg>
      </button>
    </div>

    <PlayModes {coord} {group} disabled={!reachable} {onerror} />

    <VolumeSlider
      value={group.group_volume}
      label="Group volume, {title}"
      disabled={!reachable}
      onvolume={(volume) => api.setGroupVolume(coord, volume)}
      {onerror}
    />

    <div class="actions">
      <button
        class="action"
        type="button"
        aria-expanded={expanded}
        onclick={() => (expanded = !expanded)}
      >
        Rooms
      </button>
      <button class="action" type="button" onclick={() => sheet.open()}>Group…</button>
      {#if reachable}
        <a class="action" href="#/pick/{encodeURIComponent(coord)}">Music</a>
        <a class="action" href="#/queue/{encodeURIComponent(coord)}">Queue</a>
      {:else}
        <button class="action" type="button" disabled>Music</button>
        <button class="action" type="button" disabled>Queue</button>
      {/if}
    </div>

    {#if expanded}
      <ul class="members">
        {#each card.rooms as room (room.uuid)}
          <li class="member" class:offline={!room.online}>
            <div class="member-head">
              <span class="member-name">{room.name}</span>
              {#if !room.online}<span class="tag">Offline</span>{/if}
            </div>
            <div class="member-controls">
              <div class="member-volume">
                <VolumeSlider
                  value={room.volume}
                  label="{room.name} volume"
                  icon={false}
                  disabled={!room.online}
                  onvolume={(volume) => api.setRoomVolume(room.uuid, volume)}
                  {onerror}
                />
              </div>
              <button
                class="mute"
                type="button"
                aria-label="Mute {room.name}"
                aria-pressed={muted(room)}
                disabled={!room.online}
                onclick={() => toggleMute(room)}
              >
                <svg class="glyph" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                  <path fill="currentColor" d="M3 9h4l5-4v14l-5-4H3z" />
                  {#if muted(room)}
                    <path fill="none" stroke="currentColor" stroke-width="2" d="M15 9l6 6M21 9l-6 6" />
                  {:else}
                    <path fill="none" stroke="currentColor" stroke-width="2" d="M15 9a4 4 0 0 1 0 6" />
                  {/if}
                </svg>
              </button>
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
</article>

{#if group}
  <!-- Outside the card: a closed dialog takes no grid cell, an open one is in the top layer. -->
  <GroupSheet bind:this={sheet} {coord} name={leader.name} members={group.room_uuids} {rooms} />
{/if}

<style>
  .card {
    min-width: 0;
    padding: 16px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
  }

  .card.offline {
    opacity: 0.6;
  }

  .head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    margin-bottom: 12px;
  }

  .title {
    margin: 0;
    font-size: 1.125rem;
    font-weight: 600;
  }

  .tag {
    flex: none;
    margin-left: 8px;
    padding: 2px 8px;
    border-radius: 999px;
    background: var(--border);
    color: var(--muted);
    font-size: 0.8rem;
    font-weight: 600;
  }

  .hint {
    margin: 0;
    color: var(--muted);
  }

  .now {
    display: flex;
    align-items: center;
  }

  .art-box {
    position: relative;
    flex: none;
    width: 88px;
    height: 88px;
    margin-right: 16px;
  }

  .glyph {
    display: block;
    margin: 0 auto;
  }

  .lines {
    min-width: 0; /* so the lines can be cut short */
  }

  .line1 {
    margin: 0;
    overflow: hidden;
    font-size: 1.05rem;
    font-weight: 600;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .line2 {
    margin: 0;
    overflow: hidden;
    color: var(--muted);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .transport {
    margin: 12px 0 4px;
    text-align: center;
  }

  .skip,
  .play {
    padding: 0;
    border: none;
    border-radius: 50%;
    vertical-align: middle;
    cursor: pointer;
  }

  .skip {
    width: 52px;
    height: 52px;
    margin: 0 20px;
    background: transparent;
    color: var(--text);
  }

  .skip:disabled,
  .play:disabled {
    opacity: 0.3;
    cursor: default;
  }

  .play {
    width: 64px;
    height: 64px;
    background: var(--accent);
    color: var(--accent-text);
  }

  .actions {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    grid-gap: 8px;
    margin-top: 8px;
  }

  @media (max-width: 359px) {
    .actions {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  .action {
    display: block;
    height: 44px;
    padding: 0 4px;
    overflow: hidden;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: transparent;
    color: var(--text);
    font-size: 0.95rem;
    font-weight: 500;
    line-height: 42px;
    text-align: center;
    text-decoration: none;
    white-space: nowrap;
    cursor: pointer;
  }

  .action:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .action[aria-expanded='true'] {
    background: var(--border);
  }

  .members {
    margin: 12px 0 0;
    padding: 0;
    list-style: none;
  }

  .member {
    padding-top: 8px;
    border-top: 1px solid var(--border);
  }

  .member.offline {
    color: var(--muted);
  }

  .member-head {
    display: flex;
    align-items: center;
  }

  .member-name {
    font-weight: 500;
  }

  .member-controls {
    display: flex;
    align-items: center;
  }

  .member-volume {
    flex: 1;
    min-width: 0;
  }

  .mute {
    flex: none;
    width: 44px;
    height: 44px;
    margin-left: 8px;
    padding: 0;
    border: 1px solid var(--border);
    border-radius: 50%;
    background: transparent;
    color: var(--text);
    cursor: pointer;
  }

  .mute[aria-pressed='true'] {
    border-color: var(--accent);
    background: var(--accent);
    color: var(--accent-text);
  }

  .mute:disabled {
    opacity: 0.4;
    cursor: default;
  }
</style>
