<script>
  // The display: an amber dot-matrix screen pinned at the top of every page, in a rack unit.
  // It shows, the first that applies (lib/display.svelte.js `layer`): an open one-field form, a
  // message (lib/toast.svelte.js), a knob's readout, a page's context lines, the group `shown`
  // (lib/focus.js) as now playing, spectrum bars or a clock (display.mode, DISP), or else the idle
  // screens: reels, clock and roll call, 3 minutes each.
  //
  // A message that shows while a form is open takes the form's title line instead of the screen,
  // and the form stays open. An error holds there until a keystroke in the field or a tap on the
  // dots dismisses it (as they do an error the form covered as it opened); its field keeps its
  // text, and its focus when it had it. The field is marked invalid only for the form's own
  // refused save (display.refuse), until it is typed in or that message is dismissed. A notice (a
  // search result queued) holds its usual time. The page can ask for focus back in the field
  // (display.focusForm). While its save is under way (display.setBusy) the title line ends '…'
  // and SAVE is off (aria-disabled: it keeps focus).
  //
  // The canvas is decoration (aria-hidden). What it shows is always also in a visually hidden
  // mirror (not live). The role="status" region says only news: a notice, or a change of track or
  // transport on a group shown because of the page or a recent touch (`pinned`), never one shown
  // by its turn in the rotation. Errors go to a role="alert" region. The canvas repaints at most
  // 20 times a second (10 on the TV), only when its dots change, never while the page is hidden,
  // and with still frames under prefers-reduced-motion. Now playing's cover art is the painter's
  // own layer, at double density, drawn again only for another picture, size or contrast boost.
  //
  // Its key row, one line at every width: the app's `selector` keys (a snippet: App owns what they
  // do) at the left, in a nav of the pages, and DISP and TAP at the right, or CANCEL and SAVE while
  // a form is open. Each key is 44 to 88 px wide; on a narrow phone they come down together.
  import { onMount, untrack } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Rack from '../kit/Rack.svelte'
  import { tapBeat } from '../lib/api.js'
  import { display, layer as layerOf } from '../lib/display.svelte.js'
  import { artLevels, createArtCache, loadArt } from '../lib/dots/art.js'
  import { hubTime, tapTempo, tapTimeMs, trackPosition } from '../lib/dots/beat.js'
  import { clear, createBuffer } from '../lib/dots/buffer.js'
  import {
    clockFrame,
    contextFrame,
    formFrame,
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
  import { prefs } from '../lib/prefs.svelte.js'
  import { toast } from '../lib/toast.svelte.js'

  let { live, shown = null, pinned = false, selector = undefined } = $props()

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
  // A message that showed while the form is open (not one already showing as it opened): it
  // takes the form's title line.
  const formMessage = $derived(
    display.form && toast.message && toast.message !== display.form.over ? toast.message : null,
  )
  // The field is invalid while the title line says why the form's own save was refused.
  const invalid = $derived(
    formMessage?.kind === 'error' &&
      display.refusal?.form === display.form &&
      display.refusal.text === formMessage.text,
  )
  // The form's title line; '…' after it while its save is under way (display.setBusy).
  const formTitle = $derived(
    display.form ? `${display.form.title ?? ''}${display.busy ? '…' : ''}` : '',
  )
  // A search's SAVE searches at once: it reads ENTER.
  const saveLabel = $derived(display.form?.kind === 'search' ? 'Enter' : 'Save')
  const rollCall = $derived(
    roomsByName(live.state).map((room) => ({ name: room.name, status: statusOf(room) })),
  )

  // What the dots say, as text.
  const playing = $derived(playingText(group, track, rooms))
  const mirror = $derived(mirrorText(showing))
  const alert = $derived(toast.kind === 'error' ? toast.text : '')

  /** The layer showing, in words. */
  function mirrorText(layer) {
    if (layer === 'form') return formMessage?.text ?? formTitle
    if (layer === 'message') return toast.text
    if (layer === 'value') {
      const { label, text } = display.value
      return [label, text].filter((part) => part != null && part !== '').join(': ')
    }
    if (layer === 'context') return display.context.filter(Boolean).join('. ')
    if (layer === 'group') return playing || `Nothing playing in ${rooms.join(' + ')}`
    return ''
  }

  // The status region's news: each item said is a new node, so the same words can be said again.
  let said = $state({ text: '', n: 0 })
  function say(text) {
    if (text) said = { text, n: said.n + 1 }
  }

  // A notice, as it shows.
  $effect(() => {
    const message = toast.message
    if (message?.kind === 'notice') untrack(() => say(message.text))
  })

  // A pinned group's new track or transport. Its first sight is no news (a page opening, a turn
  // in the rotation, a touch), nor is any change while the rotation shows it.
  const heardKey = $derived(
    group ? [track?.uri, track?.title, track?.artist, track?.station, SAYS[group.transport]] : null,
  )
  let heard = null // {coord, key}: the group shown and what it played when last looked at
  $effect(() => {
    const now = { coord: shown, key: heardKey?.join('\n') ?? null }
    const news = pinned
    untrack(() => {
      const changed = heard?.coord === now.coord && heard.key !== now.key
      heard = now
      if (changed && news) say(playing)
    })
  })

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
  let spectrumFor // the group and track the bars follow
  let still = null // {key, data, state}: still bars (reduced motion), worked out once
  const art = createArtCache({ load: (url) => loadArt(url) })
  let cover = null // the frame's cover art (64 × 64 levels), which the painter draws over buf

  /** One frame of the layer showing at rAF time `ms`, into `buf` (and `cover`). */
  function draw(ms) {
    const now = Date.now()
    const t = reduced ? 0 : ms / 1000 // animation time: still frames under reduced motion
    cover = null
    if (showing === 'form') formScreen(now, t)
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

  /** The form's title (or a message), a rule, and its keys' labels; the <input> sits between. */
  function formScreen(now, t) {
    const { onSave } = display.form
    const message = formMessage && { text: formMessage.text, kind: formMessage.kind }
    const age = message ? Math.max(0, (now - formMessage.at) / 1000) : 0
    const title = formTitle
    formFrame(buf, { title, save: onSave ? saveLabel : null, message, age, flash: !reduced }, t)
  }

  function groupFrame(t, now) {
    const positionS = trackPosition(group, live.sentAt, live.receivedAtMs, now)
    if (`${shown}\n${track?.uri}` !== spectrumFor) {
      spectrumFor = `${shown}\n${track?.uri}`
      spectrum = null // another group or track: the bars drop and start again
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
      // The glyph until the art loads, and if it fails. Its levels follow this device's contrast
      // boost: a flip dithers it again (once) and the painter draws the new levels.
      cover = artLevels(art.get(track?.art_url), prefs.contrastBoost)
      nowPlayingFrame(
        buf,
        {
          art: cover,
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

  /**
   * Bars standing still just after a beat (reduced motion): a few steps from dark, worked out
   * once for each tempo, phase, width, transport and volume, then copied.
   */
  function stillSpectrum(s) {
    const key = [buf.cols, s.bpm, s.phaseS, s.playing, s.volume].join()
    if (still?.key === key) {
      buf.data.set(still.data)
      return still.state
    }
    const at = { ...s, positionS: (s.phaseS ?? 0) + 0.1 }
    let state = null
    for (let i = 0; i <= 8; i++) state = spectrumFrame(buf, at, i * 0.25, state)
    still = { key, data: buf.data.slice(), state }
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
    painter?.paint(buf, cover)
  }

  function start() {
    if (!raf && !document.hidden) raf = requestAnimationFrame(frame)
  }

  function stop() {
    if (raf) cancelAnimationFrame(raf)
    raf = 0
  }

  const visibilityChanged = () => (document.hidden ? stop() : start())

  let root
  let sized = false
  let settling = 0

  /** Size the canvas to the display's width: 32 dots tall, 128 or more wide. */
  function fit() {
    const width = screen.clientWidth
    if (!width) return // not laid out (jsdom)
    painter.resize(width, window.devicePixelRatio || 1) // the same size changes nothing
    sized = true
    pitch = painter.pitch
    if (buf.cols !== painter.cols) {
      buf = createBuffer(painter.cols, DOT_ROWS)
      spectrum = null
    }
  }

  /** The page scrolls focus clear of the pinned display: --display-height, for app.css. */
  function measure() {
    document.documentElement.style.setProperty('--display-height', `${root.offsetHeight}px`)
  }

  /** A resize: measured at once; the canvas sized at once the first time, else once it settles. */
  function resized() {
    measure()
    if (!sized) {
      fit()
      return
    }
    clearTimeout(settling)
    settling = setTimeout(fit, 100)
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
    measure()
    let observer = null
    if (typeof ResizeObserver === 'function') {
      observer = new ResizeObserver(resized)
      observer.observe(root)
    } else {
      window.addEventListener('resize', resized)
    }
    document.addEventListener('visibilitychange', visibilityChanged)
    start()
    return () => {
      stop()
      clearTimeout(settling)
      observer?.disconnect()
      window.removeEventListener('resize', resized)
      document.documentElement.style.removeProperty('--display-height')
      document.removeEventListener('visibilitychange', visibilityChanged)
      motion?.removeListener?.(motionChanged)
    }
  })

  // ---- Keys --------------------------------------------------------------------------------

  /**
   * DISP: away with an error (it waits for this); else, on a group, the next mode. Off the group
   * (idle, a notice, a readout, context lines) there is no mode to change.
   */
  function next() {
    if (toast.kind === 'error') display.dismissError()
    else if (showing === 'group') display.cycle()
  }

  /**
   * A tap on the screen: to the form's field (away with an error, in its title line or under the
   * form); away with an error; else on a group, DISP.
   */
  function tapScreen() {
    if (display.form) {
      display.dismissError()
      input?.focus()
    } else if (toast.kind === 'error') display.dismissError()
    else if (showing === 'group') display.cycle()
  }

  let taps = [] // when each TAP for this group's track was (epoch ms)
  let tapsFor = null
  const TAP_WINDOW_MS = 6000

  /**
   * TAP: four taps or more in time are a tempo, sent to the hub with when the last one fell by
   * the hub's clock (hubTime); the hub locks every screen's beat to it, and decides whether the
   * tempo is the song's (TempoService.tap). Fewer are counted on the display.
   */
  function tap(event) {
    const coord = shown
    const now = tapTimeMs(event?.timeStamp, globalThis.performance?.timeOrigin, Date.now())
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
    const beat = hubTime(live.sentAt, group?.position_at, live.receivedAtMs, found.lastTapMs)
    if (beat == null) return // no time of the hub's to tell it by
    tapBeat(coord, bpm, Math.round(beat * 1000) / 1000).catch(toast.report)
  }

  // ---- The form ----------------------------------------------------------------------------

  let input = $state()
  let opener = null // what had focus before the form opened: it gets it back after

  /** Each form's input takes focus as it opens, so a phone's keyboard comes up, with the value
   * it opens with selected, so typing replaces it (a room's name, the last search). */
  function grab(node) {
    opener ??= document.activeElement
    node.focus()
    node.select()
  }

  // The form closed: focus goes back where it was, unless it has gone somewhere else since.
  $effect(() => {
    if (!display.form && opener) {
      const back = opener
      opener = null
      const lost = !document.activeElement || document.activeElement === document.body
      if (back !== document.body && back.isConnected && lost) back.focus()
    }
  })

  // Each error in the form's title line (the same refusal again too: a new message): focus goes
  // back to its field if it was on the display's own keys (SAVE) or nowhere, but is not taken
  // from the page, the selector keys among it.
  let own
  $effect(() => {
    if (formMessage?.kind !== 'error') return
    untrack(() => {
      const active = document.activeElement
      const lost = !active || active === document.body || own.contains(active)
      if (input && lost && active !== input) input.focus()
    })
  })

  // The page asks for focus in the field (display.focusForm): a question it asked about the save
  // was answered Cancel.
  $effect(() => {
    if (display.focusRequest) untrack(() => input?.focus())
  })

  /** A keystroke in the form's field: it clears an error, and goes on. */
  function typed(event) {
    if (toast.kind === 'error') toast.dismiss()
    display.inputForm(event.currentTarget.value)
  }

  function formKey(event) {
    if (event.isComposing || event.keyCode === 229) return // the IME's: it is composing
    if (event.key === 'Enter') {
      event.preventDefault()
      display.saveForm(input.value)
    } else if (event.key === 'Escape') {
      event.preventDefault()
      display.cancelForm()
    }
  }
</script>

<div class="display" bind:this={root} data-layer={showing} data-mode={display.mode}>
  {#if live.reconnecting}
    <div class="banner" role="status">Reconnecting…</div>
  {/if}
  <Rack badge="SH-1400" label="DISPLAY">
    <Panel variant="well">
      <!-- A tap on the dots is a shortcut for DISP, which keyboards and the TV use. -->
      <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
      <div class="screen" bind:this={screen} onclick={tapScreen}>
        <canvas class="dots" bind:this={canvas} aria-hidden="true"></canvas>
        <div class="spoken mirror">{mirror}</div>
        {#if display.form}
          {#key display.form}
            {@const kind = display.form.kind}
            <!-- A search is a search landmark, as its box in the page was. -->
            <div role={kind === 'search' ? 'search' : undefined}>
              <input
                class="entry"
                bind:this={input}
                use:grab
                type={kind === 'search' || kind === 'url' ? kind : 'text'}
                aria-label={display.form.title}
                aria-invalid={invalid ? 'true' : undefined}
                value={display.form.value}
                maxlength={display.form.maxLength}
                enterkeyhint={kind === 'search' ? 'search' : 'done'}
                autocomplete="off"
                autocapitalize={kind === 'text' ? undefined : 'off'}
                autocorrect="off"
                spellcheck="false"
                style="font-size: {Math.max(16, Math.round(pitch * 9))}px"
                oninput={typed}
                onkeydown={formKey}
              />
            </div>
          {/key}
        {/if}
      </div>
    </Panel>
    <div class="keys">
      {#if selector}
        <nav class="pages" aria-label="Pages">{@render selector()}</nav>
      {/if}
      <div class="own" bind:this={own}>
        {#if display.form}
          <Key icon="close" onclick={() => display.cancelForm()}>Cancel</Key>
          <!-- aria-disabled while a save is under way: a focused key that turns disabled loses
               focus. -->
          <Key
            icon={display.form.kind === 'search' ? 'enter' : 'check'}
            disabled={!display.form.onSave}
            aria-disabled={display.busy}
            onclick={() => display.saveForm(input.value)}
          >
            {saveLabel}
          </Key>
        {:else}
          <Key
            label="Display mode"
            title="Display: {MODE_NAMES[display.mode]}"
            icon="display"
            onclick={next}
          >
            Disp
          </Key>
          <Key
            label="Tap tempo"
            title="Tap along to the beat"
            icon="tempo"
            disabled={!canTap}
            onclick={tap}
          >
            Tap
          </Key>
        {/if}
      </div>
    </div>
  </Rack>
  <div class="spoken" role="status" aria-live="polite">
    {#key said.n}<span>{said.text}</span>{/key}
  </div>
  <!-- Each message a new node: the same error shown anew is said again. -->
  <div class="spoken" role="alert">{#key toast.message}<span>{alert}</span>{/key}</div>
</div>

<style>
  /* Pinned to the top while the page scrolls under it. Installed on an iPhone the page runs under
     a clear status bar (index.html): the display starts below it. */
  .display {
    position: sticky;
    top: 0;
    z-index: 2;
    padding: 8px 8px 10px;
    padding: calc(8px + env(safe-area-inset-top)) 8px 10px;
    background: var(--bg);
  }

  /* A landscape phone has no height to spare: the display scrolls away with the page (app.css
     drops the scroll padding to match). */
  @media (max-height: 500px) {
    .display {
      position: static;
    }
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

  /* No native clear (×) in the amber well: CANCEL is the way out. */
  .entry::-webkit-search-cancel-button {
    -webkit-appearance: none;
  }

  /* The key row: the selector keys (.pages) at the left, the display's own (.own) at the right.
     Each group is a grid of keys 44 to 88 px wide. Short of room, the two shrink by their widths,
     so their keys stay alike, and never under a grid's least: 44 px a key. */
  .keys {
    display: flex;
    align-items: flex-start;
    margin-top: 10px;
  }

  .pages,
  .own {
    display: grid;
    flex: 0 1 auto;
    grid-auto-flow: column;
    grid-auto-columns: minmax(44px, 88px);
    grid-gap: 8px;
  }

  .pages {
    margin-right: 8px;
  }

  /* At the right, with selector keys at the left or without. */
  .own {
    margin-left: auto;
  }

  /* A phone: the legends' letters closer, so CANCEL fits a key not much over 44 px. */
  @media (max-width: 399px) {
    .keys {
      --key-spacing: 0.06em;
    }
  }

  /* A narrow phone (320 px): six keys of 44 px fit on the line, closer together, with the display
     a little nearer the screen's edges. */
  @media (max-width: 359px) {
    .display {
      padding-right: 6px;
      padding-left: 6px;
    }

    .banner {
      margin-right: -6px;
      margin-left: -6px;
    }

    .pages,
    .own {
      grid-gap: 4px;
    }

    .pages {
      margin-right: 4px;
    }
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
