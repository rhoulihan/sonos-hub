<script>
  // Settings › Spotify: whether the hub is signed in to Spotify, as whom and until when; Connect
  // (Reconnect once signed in) signs in, Disconnect forgets the sign-in.
  //
  // Signing in without HTTPS: Spotify sends the browser back to http://127.0.0.1:8888/callback,
  // where nothing answers, so the browser shows an error page whose address holds the sign-in
  // code. The user pastes that address into the display, a PASTE ADDRESS form that opens with the
  // steps (lib/display.svelte.js), and SAVE hands it to the hub, which began the sign-in and
  // finishes it. A refusal is said with display.refuse: the display shows it in the form's title
  // line while the form stays open with the paste; it goes when the steps close. The steps are
  // open only while their form is: closed or replaced by another form, they close.
  //
  // Spotify opens from a link the user follows, not from window.open() once login() answers:
  // a window opened after an await is blocked by Safari and by Chrome 69 (the TV), and one opened
  // blank beforehand is left behind when login() fails. The steps are also read before leaving.
  //
  // The paste is a secret (it holds the code): it goes to the hub and nowhere else, never into a
  // toast, the log or a message, and the box is emptied (the form closed) once the sign-in is
  // done or dropped, or the page goes.
  import { onDestroy, onMount, tick, untrack } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import * as api from '../lib/api.js'
  import { display } from '../lib/display.svelte.js'
  import { errorText, spotifyStatus } from '../lib/format.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Confirm from './Confirm.svelte'
  import LoadError from './LoadError.svelte'

  // A reply that ends after the page has gone is only reported: nothing is read or focused.
  const mounted = trackMounted()

  let status = $state(null) // the hub's {configured, connected, display_name, expires_on}
  let failed = $state('') // why the status could not be read
  const line = $derived(status && spotifyStatus(status))

  let consent = $state(null) // Spotify's consent page for the sign-in begun here, while pasting
  let problem = '' // why the paste didn't sign in: the error message said for it
  let starting = $state(false)
  let finishing = $state(false)
  // Which sign-in the steps are for, bumped whenever they close or start again: a reply to an
  // earlier one (dropped by CANCEL or a newer Connect) leaves the steps alone.
  let attempt = 0
  let closeForm = null // closes the PASTE ADDRESS form opened for the steps
  let pasteForm = $state.raw(null) // that form
  const pasteOpen = $derived(pasteForm !== null && display.form === pasteForm)
  let connectButton = null // Connect (or Reconnect), while it is drawn
  let openLink = null // Open Spotify, while it is drawn
  // Attachments: they keep the key's element while it is drawn.
  const keepConnect = (node) => {
    connectButton = node
    return () => {
      if (connectButton === node) connectButton = null
    }
  }
  const keepOpen = (node) => {
    openLink = node
    return () => {
      if (openLink === node) openLink = null
    }
  }

  async function load() {
    try {
      status = await api.getSpotifyStatus()
      failed = ''
    } catch (error) {
      status = null
      failed = errorText(error)
    }
  }

  onMount(load)

  /** Begin a sign-in: the steps, with a link to Spotify's consent page, and an empty box. */
  async function connect() {
    if (starting) return
    starting = true
    try {
      const { url } = await api.spotifyLogin()
      if (!mounted()) return // the page has gone: no steps, and no form, for it
      stop() // any earlier sign-in's paste and problem go
      consent = url
      closeForm = display.openForm({
        title: 'PASTE ADDRESS',
        kind: 'url',
        onSave: finish,
        onCancel: cancel,
      })
      pasteForm = display.form
      await tick()
      if (mounted()) openLink?.focus()
    } catch (error) {
      toast.report(error)
    } finally {
      starting = false
    }
  }

  /**
   * Close the steps: the form (and the paste in it) goes, so does the message of its problem if
   * it still shows, and any SAVE still waiting is dropped.
   */
  function stop() {
    attempt += 1
    consent = null
    closeForm?.()
    closeForm = null
    pasteForm = null
    if (problem && toast.kind === 'error' && toast.text === problem) toast.dismiss()
    problem = ''
    finishing = false
  }

  // The page gone: the form goes too, but a SAVE on its way is still said (finish).
  onDestroy(() => closeForm?.())

  // The form gone some other way (another form opened in its place): the steps close with it.
  $effect(() => {
    if (consent && !pasteOpen) untrack(stop)
  })

  function cancel() {
    stop()
    connectButton?.focus()
  }

  /** SAVE (or Enter) in the form: the paste goes to the hub. */
  async function finish(pasted) {
    if (finishing) return
    finishing = true
    const mine = attempt
    const form = pasteForm
    display.setBusy(form, true) // SAVE off, the title line "PASTE ADDRESS…", until it settles
    try {
      const { display_name } = await api.spotifyComplete(pasted.trim())
      // Said even for a dropped sign-in: the hub is signed in all the same.
      toast.show(`Connected as ${display_name}`)
      const current = mine === attempt
      if (current) stop()
      if (!mounted()) return
      await load()
      if (current && mounted()) connectButton?.focus()
    } catch (error) {
      if (mine !== attempt) return // dropped: its problem is no longer the user's
      if (!mounted()) {
        toast.show(errorText(error)) // no field to show it on; never the paste
        return
      }
      // The hub's reason for a refused paste: in the form's title line; the field keeps focus.
      problem = errorText(error)
      display.refuse(error)
    } finally {
      if (mine === attempt) finishing = false
      display.setBusy(form, false)
    }
  }

  async function disconnect() {
    try {
      await api.spotifyLogout()
      toast.show('Disconnected from Spotify')
    } catch (error) {
      toast.report(error)
    }
    if (!mounted()) return
    await load()
    if (mounted()) connectButton?.focus()
  }
</script>

<Panel>
  <div class="card">
    {#if failed}
      <LoadError text={failed} onretry={load} />
    {:else if !status}
      <p class="hint">Loading…</p>
    {:else}
      <p class="state">{line.text}</p>
      {#if line.soon}<p class="soon">Reconnect soon</p>{/if}
      {#if status.connected}<p class="hint">If Spotify stopped working, reconnect.</p>{/if}

      {#if status.configured}
        <!-- Connect's LED is lit when it is the thing to do: not connected, or soon to end. -->
        <div class="buttons">
          <span class="slot">
            <Key
              led="amber"
              lit={!status.connected || line.soon}
              aria-disabled={starting}
              icon={starting ? 'busy' : status.connected ? 'retry' : 'connect'}
              {@attach keepConnect}
              onclick={connect}
            >
              {#if starting}<span class="spinner" aria-hidden="true"></span>{/if}
              {status.connected ? 'Reconnect' : 'Connect'}
            </Key>
          </span>
          {#if status.connected}
            <span class="slot disconnect">
              <Confirm
                label="Disconnect"
                question="Disconnect Spotify?"
                action="Disconnect"
                icon="disconnect"
                onconfirm={disconnect}
              />
            </span>
          {/if}
        </div>
      {/if}

      {#if consent && pasteOpen}
        <div class="steps-box">
          <ol class="steps">
            <li class="step">
              Choose Open Spotify, then approve access in the Spotify tab.
              <span class="step-action">
                <Key
                  href={consent}
                  target="_blank"
                  rel="noopener noreferrer"
                  led="amber"
                  lit
                  icon="external"
                  {@attach keepOpen}
                >
                  Open Spotify
                </Key>
              </span>
            </li>
            <li class="step">
              Your browser then shows an error page at 127.0.0.1 — that's expected.
            </li>
            <li class="step">
              Copy the whole address from that page's address bar, paste it into the display and
              choose Save.
            </li>
          </ol>
          {#if finishing}
            <p class="hint"><span class="spinner" aria-hidden="true"></span>Connecting…</p>
          {/if}
        </div>
      {/if}
    {/if}
  </div>
</Panel>

<style>
  .card {
    padding: 10px;
  }

  .state {
    margin: 0 2px 8px;
    font-weight: 600;
    overflow-wrap: break-word; /* the setting's name, on a narrow phone */
  }

  .soon {
    display: inline-block;
    margin: 0 2px 8px;
    padding: 2px 10px;
    border-radius: 2px;
    background: var(--warn-bg);
    color: var(--warn-text);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }

  .hint {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  /* Disconnect's question wraps onto a line of its own. */
  .buttons {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 8px;
  }

  .slot {
    display: flex;
  }

  .slot.disconnect {
    flex: 0 1 auto;
    max-width: 100%;
    margin-left: 8px;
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

  .steps-box {
    margin-top: 12px;
    padding-top: 12px;
    border-top: 1px solid #000;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  .steps {
    margin: 0 0 12px;
    padding-left: 24px;
  }

  .step {
    margin-bottom: 8px;
  }

  .step-action {
    display: flex;
    margin-top: 8px;
  }
</style>
