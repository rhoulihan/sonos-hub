<script>
  // One group as a mixer channel strip: a tape label "CH <n> · <its rooms>", a green select LED
  // lit while the display shows the group (its SEL key), what it plays, an LED ladder and a fader for the group
  // volume, the transport keys and MUTE, the play modes, GROUP… / MUSIC / QUEUE, and CONTROLS.
  // Each room's own volume and mute are in the group sheet (GROUP…).
  //
  // CONTROLS slides the room controls (RoomControls) open inside the strip, under its keys, its
  // LED lit while they are open: no modal, so the display stays in sight. One strip's are open at
  // a time across the page (lib/controls.svelte.js): opening them closes any other's. They stay
  // open while the strip does, following its coordinator as its group changes; the strip gone
  // (its coordinator joined another group) or left without a group, they close; focus that was in
  // them goes to the strip's tape, or to the tape of the strip its coordinator joined (Rooms).
  // Focus goes into them as they open; Escape closes them, and focus goes back to CONTROLS, unless
  // it is in a field or a list, whose own it is. The slide takes 200 ms (max-height and opacity:
  // Chrome 69 has those); under reduced motion there is none. Sliding closed they take no taps,
  // and are hidden as the slide ends.
  //
  // A tap anywhere on the strip selects it: its group goes on the display (focus.touch), as a
  // request to the group does; for the keyboard, SEL is a key. A room no group lists selects
  // nothing.
  //
  // Offline is per room: with the coordinator offline the group's own controls are off (they go
  // to the coordinator), but its other rooms still work, MUTE among them (it goes to each room).
  // CONTROLS is off too, unless its controls are open already: it can still close them, and they
  // say why a change fails. A room no group lists (`card.group` null) only says it's offline.
  import { onDestroy, tick, untrack } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Led from '../kit/Led.svelte'
  import Panel from '../kit/Panel.svelte'
  import TapeLabel from '../kit/TapeLabel.svelte'
  import * as api from '../lib/api.js'
  import { controls } from '../lib/controls.svelte.js'
  import { focus } from '../lib/focus.svelte.js'
  import { nowPlaying } from '../lib/format.js'
  import { groupTitle } from '../lib/groups.js'
  import Art from './Art.svelte'
  import GroupSheet from './GroupSheet.svelte'
  import PlayModes from './PlayModes.svelte'
  import RoomControls from './RoomControls.svelte'
  import VolumeSlider from './VolumeSlider.svelte'

  // `channel`: the strip's 1-based place on Rooms. `selected`: the display shows this group.
  let { card, rooms, channel, selected = false, onerror } = $props()

  const coord = $derived(card.key)
  const group = $derived(card.group)
  const leader = $derived(card.rooms[0]) // the coordinator
  const title = $derived(groupTitle(card))
  const tape = $derived(['CH ' + channel, ...card.rooms.map((room) => room.name)].join(' · '))
  const reachable = $derived(leader.online) // group commands go to the coordinator
  const track = $derived(group?.track)
  const lines = $derived(nowPlaying(track))
  // A stream has no next or previous track: the hub would answer 409.
  const radio = $derived(Boolean(track?.station))
  // MUTE mutes each room of the group that answers; it is lit when they all are muted.
  const answering = $derived(card.rooms.filter((room) => room.online))

  let sheet = $state() // the GroupSheet, while the strip has a group

  // Play/pause and MUTE show what a tap asked for at once, while its request is in flight; once
  // the last one for that key settles, the hub's state wins (as with the faders).
  let intended = $state({}) // 'play' or 'mute' -> the value asked for
  const inFlight = {} // the same keys -> the latest request
  const playing = $derived(
    intended.play ?? (group?.transport === 'PLAYING' || group?.transport === 'TRANSITIONING'),
  )
  const muted = $derived(
    intended.mute ?? (answering.length > 0 && answering.every((room) => room.muted)),
  )

  /** Put the group on the display. */
  function select() {
    if (group) focus.touch(coord)
  }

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

  /** MUTE: one request per room that answers. Its key shows the mute asked for until every room
   * has answered; then the first refusal (in the strip's room order), if any, is said. */
  function toggleMute() {
    const mute = !muted
    const requests = answering.map((room) => api.setMute(room.uuid, mute))
    optimistic('mute', mute, allAnswered(requests))
  }

  /** Settles once every request has, rejecting with the first refusal among them. */
  async function allAnswered(requests) {
    const refused = (await Promise.allSettled(requests)).find((r) => r.status === 'rejected')
    if (refused) throw refused.reason
  }

  // -- CONTROLS ---------------------------------------------------------------

  const SLIDE_MS = 200
  const open = $derived(Boolean(group) && controls.open === coord)
  let drawer = $state() // the panel's box, which slides
  let controlsKey = null // the CONTROLS key
  let drawn = $state(false) // the controls are drawn: open, or sliding closed
  let opened = $state(0) // counts openings: each draws them afresh, so they read the room again
  let expanded = $state(false) // sliding open, or open
  let settled = $state(false) // open, the slide done: no limit on its height
  let slideTimer = null

  // Left without a group (its coordinator out of the topology): nothing to control.
  $effect(() => {
    if (!group) untrack(() => controls.hide(coord))
  })
  // The strip gone (its coordinator joined another group), or the page.
  onDestroy(() => {
    clearTimeout(slideTimer)
    controls.hide(coord)
  })

  // Opened here, or closed from anywhere (another strip's opened, this group gone).
  $effect(() => {
    const opening = open
    untrack(() => (opening ? slideOpen() : slideClosed()))
  })

  /** Whether the page asks for no animation: then the slide is none. */
  const still = () => Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)

  /** `done` once the slide has had its time (at once with none). */
  function afterSlide(done) {
    clearTimeout(slideTimer)
    if (still()) done()
    else slideTimer = setTimeout(done, SLIDE_MS)
  }

  function slideOpen() {
    if (drawer) drawer.style.maxHeight = '' // a closing slide's own, if one was under way
    opened += 1
    drawn = true
    expanded = true
    settled = false
    afterSlide(() => (settled = true))
  }

  function slideClosed() {
    if (!drawn) return
    // Settled, it has no height limit to slide from: pin its height, then slide that to 0.
    if (settled && drawer) {
      drawer.style.maxHeight = `${drawer.scrollHeight}px`
      void drawer.offsetHeight // the browser takes the pinned height before the 0
      drawer.style.maxHeight = '0px'
    }
    expanded = false
    settled = false
    afterSlide(() => {
      drawn = false
      if (drawer) drawer.style.maxHeight = ''
    })
  }

  async function toggleControls() {
    if (open) {
      controls.hide(coord)
      return
    }
    controls.show(coord)
    await tick()
    drawer?.focus()
  }

  // Inputs that are not typed into: an Escape on one is the panel's.
  const UNTYPED = new Set(['button', 'checkbox', 'radio', 'range', 'reset', 'submit'])

  /** Whether `element` takes Escape for its own: a field typed into, a list to choose from. */
  const ownsEscape = (element) =>
    element.tagName === 'SELECT' ||
    element.tagName === 'TEXTAREA' ||
    (element.tagName === 'INPUT' && !UNTYPED.has(element.type))

  /** Escape on CONTROLS, or in the open controls (not a field's or a list's): they close, focus
   * on CONTROLS, and the Escape goes no further. */
  function escape(event) {
    if (event.key !== 'Escape' || !open || ownsEscape(event.target)) return
    event.preventDefault()
    controls.hide(coord)
    controlsKey?.focus()
  }

  /** An attachment: the CONTROLS key's button, while it is drawn. */
  const keepControlsKey = (node) => {
    controlsKey = node
    return () => {
      if (controlsKey === node) controlsKey = null
    }
  }
</script>

<!-- Pointer taps anywhere select the strip; the keyboard has SEL, a key, for the same. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<article
  class="strip"
  class:offline={!group}
  aria-labelledby="ch-{coord}"
  onclick={select}
>
  <Panel>
    <div class="face">
      <div class="head">
        <!-- It takes focus that its controls had when they closed by themselves (not by Tab). -->
        <h2 class="name" id="ch-{coord}" tabindex="-1"><TapeLabel text={tape} wrap /></h2>
        {#if group}
          <button
            type="button"
            class="sel"
            aria-label="Select {title}"
            aria-pressed={selected ? 'true' : 'false'}
            onclick={select}><span class="silk" aria-hidden="true">Sel</span><Led color="green" on={selected} /></button
          >
        {:else if !reachable}
          <span class="tag">Offline</span>
        {/if}
      </div>
      {#if selected}<p class="spoken">On the display</p>{/if}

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
        <div class="volume">
          <VolumeSlider
            value={group.group_volume}
            label="Group volume, {title}"
            disabled={!reachable}
            onvolume={(volume) => api.setGroupVolume(coord, volume)}
            {onerror}
          />
        </div>

        <div class="keys">
          <Key
            label="Previous track"
            disabled={!reachable || radio}
            onclick={() => send(api.previous(coord))}
          >
            <svg class="glyph" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
              <path fill="currentColor" d="M6 5h2v14H6zM19 5v14L9 12z" />
            </svg>
          </Key>
          <Key
            label={playing ? 'Pause' : 'Play'}
            led="green"
            lit={playing}
            disabled={!reachable}
            onclick={togglePlay}
          >
            <svg class="glyph" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
              {#if playing}
                <path fill="currentColor" d="M7 5h4v14H7zM13 5h4v14h-4z" />
              {:else}
                <path fill="currentColor" d="M8 5v14l11-7z" />
              {/if}
            </svg>
          </Key>
          <Key label="Next track" disabled={!reachable || radio} onclick={() => send(api.next(coord))}>
            <svg class="glyph" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
              <path fill="currentColor" d="M16 5h2v14h-2zM5 5v14l10-7z" />
            </svg>
          </Key>
          <Key
            led="red"
            lit={muted}
            pressed={muted}
            icon="mute"
            disabled={answering.length === 0}
            onclick={toggleMute}>Mute</Key
          >
        </div>

        <div class="modes">
          <PlayModes {coord} {group} disabled={!reachable} {onerror} />
        </div>

        <div class="keys actions">
          <Key icon="link" onclick={() => sheet.open()}>Group…</Key>
          <Key href="#/pick/{encodeURIComponent(coord)}" icon="music" disabled={!reachable}>
            Music
          </Key>
          <Key href="#/queue/{encodeURIComponent(coord)}" icon="queue" disabled={!reachable}>
            Queue
          </Key>
        </div>

        <!-- Its own row, across the strip: the panel slides open under it. -->
        <div class="keys wide">
          <Key
            led="amber"
            lit={open}
            label="Room controls for {title}"
            aria-expanded={open}
            aria-controls="controls-{coord}"
            icon="sliders"
            disabled={!reachable && !open}
            onclick={toggleControls}
            onkeydown={escape}
            {@attach keepControlsKey}>Controls</Key
          >
        </div>
      {/if}
    </div>

    {#if group}
      <!-- A region while it is drawn, named by the strip's tape; Escape anywhere in it closes it. -->
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <div
        class="drawer"
        class:open={expanded}
        class:settled
        id="controls-{coord}"
        role={drawn ? 'region' : undefined}
        aria-labelledby={drawn ? `ch-${coord}` : undefined}
        tabindex="-1"
        bind:this={drawer}
        onkeydown={escape}
      >
        {#if drawn}
          {#key opened}
            <RoomControls {rooms} choices={card.rooms} active={open} />
          {/key}
        {/if}
      </div>
    {/if}
  </Panel>
</article>

{#if group}
  <!-- Outside the strip: a closed dialog takes no room, an open one is in the top layer. -->
  <GroupSheet bind:this={sheet} {coord} name={leader.name} members={group.room_uuids} {rooms} />
{/if}

<style>
  /* Stacked on a phone; from 900 px, the console: strips 300 px wide side by side (Rooms.svelte
     wraps them), spaced by their margins. */
  .strip {
    min-width: 0;
    margin: 0 0 12px;
  }

  .strip.offline {
    opacity: 0.6;
  }

  @media (min-width: 900px) {
    .strip {
      flex: none;
      width: 300px;
      margin: 0 16px 16px 0;
    }
  }

  .face {
    padding: 10px 10px 12px;
  }

  .head {
    display: flex;
    align-items: center;
    margin-bottom: 10px;
  }

  .name {
    flex: 1;
    min-width: 0;
    margin: 0;
    font-size: 12px;
    line-height: 1.4;
  }

  /* The select LED, silkscreened SEL as on a mixer: a key, a 44 px touch target, its margins
     taking back the height so the tape's line stays as it was. */
  .sel {
    display: flex;
    flex: none;
    align-items: center;
    justify-content: flex-end;
    min-width: 44px;
    min-height: 44px;
    margin: -14px -6px -14px 4px;
    padding: 0 6px;
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    line-height: 1;
    cursor: pointer;
  }


  .silk {
    margin-right: 5px;
    color: var(--muted);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    vertical-align: middle;
  }

  .tag {
    flex: none;
    margin-left: 8px;
    padding: 2px 8px;
    border-radius: 2px;
    background: var(--panel-1);
    color: var(--muted);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.12em;
    text-transform: uppercase;
  }

  /* Said by screen readers, not shown: the LED says it to the eye. */
  .spoken {
    position: absolute;
    width: 1px;
    height: 1px;
    margin: -1px;
    padding: 0;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
    border: 0;
  }

  .hint {
    margin: 0;
    color: var(--muted);
  }

  .now {
    display: flex;
    align-items: center;
    min-height: 64px;
  }

  .art-box {
    position: relative;
    flex: none;
    width: 64px;
    height: 64px;
    margin-right: 12px;
  }

  /* The whole title and artist, as real text: they wrap rather than cut. */
  .lines {
    min-width: 0;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    overflow-wrap: break-word;
    word-wrap: break-word;
  }

  .line1 {
    margin: 0;
    font-size: 19px;
    font-weight: 600;
    line-height: 1.15;
  }

  .line2 {
    margin: 2px 0 0;
    color: var(--muted);
    font-size: 16px;
    font-weight: 500;
    line-height: 1.2;
  }

  .volume {
    margin-top: 12px;
  }

  .keys {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    grid-gap: 6px;
    margin-top: 8px;
  }

  .keys.actions {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .keys.wide {
    grid-template-columns: minmax(0, 1fr);
  }

  /* The room controls' box: closed, no height and clear; open, as tall as they are. Sliding, its
     max-height goes to 800 px (taller than the controls drawn so far: they are as tall as they
     are, and the transition takes the 200 ms whatever the height) and back to 0; once settled it
     has no limit, so the controls can grow (AUTOPLAY's settings). Sliding closed, they take no
     taps, and they are hidden (out of the Tab order too) as the slide ends; opening, they show at
     once, so focus can go in. */
  .drawer {
    max-height: 0;
    overflow: hidden;
    opacity: 0;
    visibility: hidden;
    pointer-events: none;
    transition:
      max-height 200ms ease,
      opacity 200ms ease,
      visibility 0s linear 200ms;
  }

  .drawer.open {
    max-height: 800px;
    opacity: 1;
    visibility: visible;
    pointer-events: auto;
    transition-delay: 0s;
  }

  .drawer.settled {
    max-height: none;
    overflow: visible;
  }

  /* Focus on the box as it opens: a faint ring just inside its edge. */
  .drawer:focus {
    outline: 1px solid var(--muted);
    outline-offset: -1px;
  }

  @media (prefers-reduced-motion: reduce) {
    .drawer {
      transition: none;
    }
  }

  .modes {
    margin-top: 8px;
  }

  .glyph {
    display: block;
  }
</style>
