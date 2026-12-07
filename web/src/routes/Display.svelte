<script>
  // The display: an amber dot-matrix screen pinned at the top of every page, in a rack unit.
  // It shows, the first that applies (lib/display.svelte.js `layer`): an open one-field form, a
  // message (lib/toast.svelte.js), a knob's readout, a page's context lines, the group `shown`
  // (lib/focus.js) as now playing, spectrum bars or a clock (display.mode, DISP), or else the idle
  // screens: reels, clock and roll call, 3 minutes each.
  //
  // The canvas is decoration (aria-hidden): a visually hidden live region says the message, or
  // what the group plays; an error goes to a role="alert" region. The canvas repaints at most
  // 20 times a second (10 on the TV), only when its dots change, never while the page is hidden,
  // and with still frames under prefers-reduced-motion.
  import { onMount } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Rack from '../kit/Rack.svelte'
  import { tapBeat } from '../lib/api.js'
  import { display, layer as layerOf } from '../lib/display.svelte.js'
  import { createArtCache, loadArt } from '../lib/dots/art.js'
  import { tapTempo, trackPosition } from '../lib/dots/beat.js'
  import {
    clear,
    createBuffer,
    drawFitted,
    drawText,
    setDot,
    textWidth,
  } from '../lib/dots/buffer.js'
  import {
    clockFrame,
    contextFrame,
    messageFrame,
    nowPlayingFrame,
    reelsFrame,
    rollCallFrame,
    spectrumFrame,
    valueFrame,
  } from '../lib/dots/frames.js'
  import { DOT_ROWS, createPainter } from '../lib/dots/painter.js'
  import { focus } from '../lib/focus.svelte.js'
  import { groupCard, roomsByName } from '../lib/groups.js'
  import { toast } from '../lib/toast.svelte.js'

  let { live, shown = null } = $props()

  /** Each idle screen holds 3 minutes. */
  const IDLE_MS = 180000
  const IDLE = ['reels', 'clock', 'rollcall']
  const FPS = focus.isTV ? 10 : 20
  const MODE_NAMES = { now: 'Now playing', spectrum: 'Spectrum', clock: 'Clock' }
  const TRANSPORT = { PLAYING: '▶', TRANSITIONING: '▶', PAUSED_PLAYBACK: '‖' }
  const SAYS = { PLAYING: 'Now playing', TRANSITIONING: 'Now playing', PAUSED_PLAYBACK: 'Paused' }

  const card = $derived(shown ? groupCard(live.state, shown) : null)
  const group = $derived(card?.group ?? null)
  const rooms = $derived(card ? card.rooms.map((room) => room.name) : [])
  const track = $derived(group?.track ?? null)
  const showing = $derived(
    layerOf({
      form: display.form,
      message: toast.message,
      value: display.value,
      context: display.context,
      group,
    }),
  )
  const canTap = $derived(Boolean(track?.uri))
  const rollCall = $derived(
    roomsByName(live.state).map((room) => ({ name: room.name, status: statusOf(room) })),
  )

  // The live regions: what the dots say, as text.
  const playing = $derived(playingText(group, track, rooms))
  const status = $derived(toast.kind === 'notice' ? toast.text : playing)
  const alert = $derived(toast.kind === 'error' ? toast.text : '')

  /** "Now playing: <title> by <artist> in <rooms>" (or Paused, Stopped); '' for no track. */
  function playingText(group, track, rooms) {
    const title = track?.title ?? track?.station
    if (!group || !title) return ''
    const by = track.title && track.artist ? ` by ${track.artist}` : ''
    return `${SAYS[group.transport] ?? 'Stopped'}: ${title}${by} in ${rooms.join(' + ')}`
  }

  /** A room's line in the roll call: offline, or its group's transport. */
  function statusOf(room) {
    if (!room.online) return 'OFFLINE'
    const own = live.state?.groups.find((g) => g.room_uuids.includes(room.uuid))
    return TRANSPORT[own?.transport] ?? '■'
  }

  // ---- Painting ----------------------------------------------------------------------------

  let screen
  let canvas
  let pitch = $state(0) // CSS px a dot: the form's input is sized to it
  let painter = null
  let buf = createBuffer(128, DOT_ROWS)
  let raf = 0
  let last = -Infinity // when the last frame was drawn (rAF ms)
  let reduced = false
  let spectrum = null // spectrumFrame's state, carried frame to frame
  let spectrumTrack // the track URI the bars follow
  const art = createArtCache({ load: (url) => loadArt(url) })

  /** One frame of the layer showing at rAF time `ms`, into `buf`. */
  function draw(ms) {
    const now = Date.now()
    const t = reduced ? 0 : ms / 1000 // animation time: still frames under reduced motion
    if (showing === 'form') formFrame(t)
    else if (showing === 'message') messageScreen(now)
    else if (showing === 'value') valueFrame(buf, display.value)
    else if (showing === 'context') contextFrame(buf, display.context, t)
    else if (showing === 'group') groupFrame(t, now)
    else idleFrame(t, now)
  }

  /** The message: an error flashes as it comes; a long one pages every 3 s. */
  function messageScreen(now) {
    const message = toast.message
    const age = Math.max(0, (now - message.at) / 1000)
    messageFrame(buf, message, age)
    if (!reduced && message.kind === 'error' && age < 0.6 && Math.floor(age * 10) % 2) clear(buf)
  }

  /** The form's title, a rule, and its keys' labels; the real <input> sits over the middle. */
  function formFrame(t) {
    const { cols } = buf
    clear(buf)
    drawFitted(buf, display.form.title ?? '', 2, cols, 1, t)
    for (let x = 0; x < cols; x += 2) setDot(buf, x, 9, 0.35)
    drawText(buf, '< CANCEL', 2, 25, { v: 0.5 })
    if (display.form.onSave) drawText(buf, 'SAVE >', cols - 2 - textWidth('SAVE >'), 25, { v: 0.5 })
  }

  function groupFrame(t, now) {
    const positionS = trackPosition(group, live.sentAt, live.receivedAtMs, now)
    if (track?.uri !== spectrumTrack) {
      spectrumTrack = track?.uri
      spectrum = null // a new track: the bars drop and start again
    }
    if (display.mode === 'spectrum') {
      const s = {
        bpm: group.bpm,
        phaseS: group.beat_phase_s,
        positionS,
        playing: group.transport === 'PLAYING',
        volume: group.group_volume,
      }
      spectrum = reduced ? stillSpectrum(s) : spectrumFrame(buf, s, t, spectrum)
    } else if (display.mode === 'clock') {
      clockFrame(buf, clockDate(now), t)
    } else {
      nowPlayingFrame(
        buf,
        {
          art: art.get(track?.art_url) ?? null, // the glyph until it loads, and if it fails
          glyph: track?.station ? 'radio' : 'note',
          rooms,
          title: track?.title ?? track?.station ?? null,
          artist: track?.artist ?? null,
          album: track?.album ?? null,
          positionS,
          durationS: group.duration_s ?? null,
          transport: group.transport,
        },
        t,
      )
    }
  }

  /** Bars standing still just after a beat (reduced motion): a few steps from dark. */
  function stillSpectrum(s) {
    const still = { ...s, positionS: (s.phaseS ?? 0) + 0.1 }
    let state = null
    for (let i = 0; i <= 8; i++) state = spectrumFrame(buf, still, i * 0.25, state)
    return state
  }

  function idleFrame(t, now) {
    const turn = IDLE[Math.floor(now / IDLE_MS) % IDLE.length]
    if (turn === 'reels') reelsFrame(buf, t)
    else if (turn === 'clock') clockFrame(buf, clockDate(now), t)
    else rollCallFrame(buf, rollCall, clockDate(now), t)
  }

  /** Now, for a clock; under reduced motion on the whole second, so its colon doesn't blink. */
  const clockDate = (now) => new Date(reduced ? Math.floor(now / 1000) * 1000 : now)

  /** rAF: draw and paint at most FPS times a second, on average, whatever the screen's rate. */
  function frame(ms) {
    raf = requestAnimationFrame(frame)
    const interval = 1000 / FPS
    const since = ms - last
    if (since < interval - 4) return
    last = since < 2 * interval ? last + interval : ms
    draw(ms)
    painter?.paint(buf)
  }

  function start() {
    if (!raf && !document.hidden) raf = requestAnimationFrame(frame)
  }

  function stop() {
    if (raf) cancelAnimationFrame(raf)
    raf = 0
  }

  const visibilityChanged = () => (document.hidden ? stop() : start())

  let fitted = '' // the width and pixel ratio the canvas was sized for

  /**
   * Size the canvas to the display's width: 32 dots tall, 128 or more wide. Its new height
   * resizes the screen too, which calls this again: the same width is left alone.
   */
  function fit() {
    const width = screen.clientWidth
    const dpr = window.devicePixelRatio || 1
    if (!width || `${width}x${dpr}` === fitted) return // not laid out (jsdom), or no change
    fitted = `${width}x${dpr}`
    painter.resize(width, dpr)
    pitch = painter.pitch
    if (buf.cols !== painter.cols) {
      buf = createBuffer(painter.cols, DOT_ROWS)
      spectrum = null
    }
  }

  onMount(() => {
    const css = getComputedStyle(screen)
    painter = createPainter(canvas, {
      color: css.getPropertyValue('--amber').trim() || undefined,
      well: css.getPropertyValue('--well').trim() || undefined,
    })
    const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    reduced = Boolean(motion?.matches)
    const motionChanged = (event) => (reduced = event.matches)
    motion?.addListener?.(motionChanged) // addEventListener on a MediaQueryList is Chrome 76+
    fit()
    let observer = null
    if (typeof ResizeObserver === 'function') {
      observer = new ResizeObserver(fit)
      observer.observe(screen)
    } else {
      window.addEventListener('resize', fit)
    }
    document.addEventListener('visibilitychange', visibilityChanged)
    start()
    return () => {
      stop()
      observer?.disconnect()
      window.removeEventListener('resize', fit)
      document.removeEventListener('visibilitychange', visibilityChanged)
      motion?.removeListener?.(motionChanged)
    }
  })

  // ---- Keys --------------------------------------------------------------------------------

  /** A tap on the screen, or DISP: away with an error (it waits for this), else the next mode. */
  function next() {
    if (toast.kind === 'error') toast.dismiss()
    else display.cycle()
  }

  function tapScreen() {
    if (display.form) input?.focus()
    else next()
  }

  let taps = [] // Date.now() of each TAP for this group's track
  let tapsFor = null
  const TAP_WINDOW_MS = 6000

  function tap() {
    const coord = shown
    const now = Date.now()
    const key = `${coord}\n${track?.uri}`
    if (tapsFor !== key) taps = []
    tapsFor = key
    taps = [...taps.filter((at) => now - at <= TAP_WINDOW_MS), now]
    const found = tapTempo(taps)
    if (!found) {
      display.showValue({ label: 'TAP TEMPO', text: '·'.repeat(Math.min(taps.length, 3)) })
      return
    }
    const bpm = Math.round(found.bpm * 10) / 10
    const text = String(Math.round(bpm))
    display.showValue({ label: 'TAP TEMPO', value: bpm, min: 40, max: 250, text })
    const beatAt = trackPosition(group, live.sentAt, live.receivedAtMs, found.lastTapMs)
    if (beatAt == null) return // no position to lock the beat to
    tapBeat(coord, bpm, Math.round(beatAt * 1000) / 1000).catch(toast.report)
  }

  // ---- The form ----------------------------------------------------------------------------

  let input = $state()
  let opener = null // what had focus before the form opened: it gets it back after

  /** Each form's input takes focus as it opens, so a phone's keyboard comes up. */
  function grab(node) {
    opener ??= document.activeElement
    node.focus()
  }

  // The form closed: focus goes back where it was, unless it has gone somewhere else since.
  $effect(() => {
    if (!display.form && opener) {
      const back = opener
      opener = null
      const lost = !document.activeElement || document.activeElement === document.body
      if (back.isConnected && lost) back.focus()
    }
  })

  function formKey(event) {
    if (event.key === 'Enter') {
      event.preventDefault()
      display.saveForm(input.value)
    } else if (event.key === 'Escape') {
      event.preventDefault()
      display.cancelForm()
    }
  }
</script>

<div class="display" data-layer={showing} data-mode={display.mode}>
  {#if live.reconnecting}
    <div class="banner" role="status">Reconnecting…</div>
  {/if}
  <Rack label="DISPLAY">
    <Panel variant="well">
      <!-- A tap on the dots is a shortcut for DISP, which keyboards and the TV use. -->
      <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
      <div class="screen" bind:this={screen} onclick={tapScreen}>
        <canvas class="dots" bind:this={canvas} aria-hidden="true"></canvas>
        {#if display.form}
          {#key display.form}
            <input
              class="entry"
              bind:this={input}
              use:grab
              type={display.form.kind === 'search' ? 'search' : 'text'}
              aria-label={display.form.title}
              value={display.form.value}
              maxlength={display.form.maxLength}
              enterkeyhint={display.form.kind === 'search' ? 'search' : 'done'}
              autocomplete="off"
              spellcheck="false"
              style="font-size: {Math.max(16, Math.round(pitch * 9))}px"
              oninput={(event) => display.inputForm(event.currentTarget.value)}
              onkeydown={formKey}
            />
          {/key}
        {/if}
      </div>
    </Panel>
    <div class="keys">
      {#if display.form}
        <Key onclick={() => display.cancelForm()}>Cancel</Key>
        <Key disabled={!display.form.onSave} onclick={() => display.saveForm(input.value)}>
          Save
        </Key>
      {:else}
        <Key title="Display: {MODE_NAMES[display.mode]}" onclick={next}>Disp</Key>
        <Key title="Tap along to the beat" disabled={!canTap} onclick={tap}>Tap</Key>
      {/if}
    </div>
  </Rack>
  <div class="spoken" role="status" aria-live="polite">{status}</div>
  <div class="spoken" role="alert">{alert}</div>
</div>

<style>
  /* Pinned to the top while the page scrolls under it. */
  .display {
    position: sticky;
    top: 0;
    z-index: 2;
    padding: 8px 8px 10px;
    background: var(--bg);
  }

  .banner {
    margin: -8px -8px 8px;
    padding: 8px 16px;
    background: var(--warn-bg);
    color: var(--warn-text);
    text-align: center;
    font-size: 0.9rem;
  }

  .screen {
    position: relative;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }

  .dots {
    display: block;
    width: 100%;
    border-radius: 2px;
    background: var(--well);
  }

  /* The form's real input, over the dots under the title line: amber, glowing, a pixel face. */
  .entry {
    position: absolute;
    top: 33%;
    left: 1.5%;
    width: 97%;
    height: 40%;
    margin: 0;
    padding: 0 4px;
    border: 0;
    border-radius: 0;
    background: var(--well);
    color: var(--amber);
    caret-color: var(--amber);
    font-family: 'VT323', monospace;
    line-height: 1;
    text-shadow: 0 0 6px currentColor;
    -webkit-appearance: none;
  }

  .entry:focus {
    outline: 1px solid var(--amber);
    outline-offset: 0;
  }

  .keys {
    display: grid;
    grid-template-columns: 88px 88px;
    grid-gap: 8px;
    justify-content: end;
    margin-top: 10px;
  }

  /* Said by screen readers, not shown. */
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
</style>
