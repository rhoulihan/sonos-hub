<script>
  // Settings › Spotify: whether the hub is signed in to Spotify, as whom and until when; Connect
  // (Reconnect once signed in) signs in, Disconnect forgets the sign-in.
  //
  // Signing in without HTTPS: Spotify sends the browser back to http://127.0.0.1:8888/callback,
  // where nothing answers, so the browser shows an error page whose address holds the sign-in
  // code. The user pastes that address here and the hub, which began the sign-in, finishes it.
  //
  // Spotify opens from a link the user follows, not from window.open() once login() answers:
  // a window opened after an await is blocked by Safari and by Chrome 69 (the TV), and one opened
  // blank beforehand is left behind when login() fails. The steps are also read before leaving.
  //
  // The paste is a secret (it holds the code): it goes to the hub and nowhere else, never into a
  // toast, the log or a message, and the box is emptied once the sign-in is done or dropped.
  import { onMount, tick } from 'svelte'
  import * as api from '../lib/api.js'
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
  let pasted = $state('')
  let problem = $state('') // why the paste didn't sign in
  let starting = $state(false)
  let finishing = $state(false)
  // Which sign-in the steps are for, bumped whenever they close or start again: a reply to an
  // earlier one (dropped by Cancel or a newer Connect) leaves the steps alone.
  let attempt = 0
  let connectButton = $state()
  let openLink = $state()
  let pasteBox = $state()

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
      stop() // any earlier sign-in's paste and problem go
      consent = url
      await tick()
      if (mounted()) openLink?.focus()
    } catch (error) {
      toast.report(error)
    } finally {
      starting = false
    }
  }

  /** Close the steps; the paste is forgotten, and any Finish still waiting is dropped. */
  function stop() {
    attempt += 1
    consent = null
    pasted = ''
    problem = ''
    finishing = false
  }

  function cancel() {
    stop()
    connectButton?.focus()
  }

  async function finish(event) {
    event.preventDefault()
    if (finishing) return
    finishing = true
    const mine = attempt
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
      problem = errorText(error) // the hub's reason for a refused paste
      pasteBox?.focus()
    } finally {
      if (mine === attempt) finishing = false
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
      <div class="buttons">
        <button
          class={status.connected && !line.soon ? 'secondary connect' : 'primary connect'}
          type="button"
          aria-disabled={starting}
          bind:this={connectButton}
          onclick={connect}
        >
          {#if starting}<span class="spinner" aria-hidden="true"></span>{/if}
          {status.connected ? 'Reconnect' : 'Connect'}
        </button>
        {#if status.connected}
          <Confirm
            label="Disconnect"
            question="Disconnect Spotify?"
            action="Disconnect"
            onconfirm={disconnect}
          />
        {/if}
      </div>
    {/if}

    {#if consent}
      <form class="steps-form" novalidate onsubmit={finish}>
        <ol class="steps">
          <li class="step">
            Choose Open Spotify, then approve access in the Spotify tab.
            <span class="step-action">
              <a
                class="primary open"
                href={consent}
                target="_blank"
                rel="noopener noreferrer"
                bind:this={openLink}
              >
                Open Spotify
              </a>
            </span>
          </li>
          <li class="step">
            Your browser then shows an error page at 127.0.0.1 — that's expected.
          </li>
          <li class="step">
            Copy the whole address from that page's address bar and paste it here.
          </li>
        </ol>
        <label class="label" for="spotify-pasted">Address from the error page</label>
        <textarea
          class="input"
          id="spotify-pasted"
          rows="3"
          autocomplete="off"
          autocapitalize="off"
          autocorrect="off"
          spellcheck="false"
          aria-invalid={!!problem}
          aria-describedby={problem ? 'spotify-pasted-problem' : undefined}
          bind:value={pasted}
          bind:this={pasteBox}
        ></textarea>
        {#if problem}<p class="problem" id="spotify-pasted-problem">{problem}</p>{/if}
        <div class="form-buttons">
          <button class="primary finish" type="submit" aria-disabled={finishing}>
            {#if finishing}<span class="spinner" aria-hidden="true"></span>{/if}
            Finish connecting
          </button>
          <button class="secondary cancel" type="button" onclick={cancel}>Cancel</button>
        </div>
      </form>
    {/if}
  {/if}
</div>

<style>
  .card {
    max-width: 480px;
    padding: 16px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
  }

  .state {
    margin: 0 0 8px;
    font-weight: 600;
    overflow-wrap: break-word; /* the setting's name, on a narrow phone */
  }

  .soon {
    display: inline-block;
    margin: 0 0 8px;
    padding: 2px 10px;
    border-radius: 6px;
    background: var(--warn-bg);
    color: var(--warn-text);
    font-weight: 600;
  }

  .hint {
    margin: 0 0 8px;
    color: var(--muted);
  }

  /* Disconnect's question wraps onto a line of its own. */
  .buttons {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 8px;
  }

  .primary,
  .secondary {
    min-height: 44px;
    padding: 0 18px;
    border-radius: 10px;
    font-weight: 600;
    cursor: pointer;
  }

  .primary {
    border: none;
    background: var(--accent);
    color: var(--accent-text);
  }

  .primary[aria-disabled='true'] {
    opacity: 0.6;
    cursor: progress;
  }

  .secondary {
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text);
    font-weight: 500;
  }

  .primary.connect,
  .secondary.connect {
    margin-right: 8px;
  }

  /* On a narrow phone Cancel wraps below Finish connecting: the top margins keep them apart. */
  .form-buttons {
    margin-top: 8px;
  }

  .primary.finish,
  .secondary.cancel {
    margin-top: 8px;
  }

  .primary.finish {
    margin-right: 8px;
  }

  .primary.open {
    display: inline-block;
    line-height: 44px;
    text-decoration: none;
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

  .steps-form {
    margin-top: 16px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
  }

  .steps {
    margin: 0 0 16px;
    padding-left: 24px;
  }

  .step {
    margin-bottom: 8px;
  }

  .step-action {
    display: block;
    margin-top: 8px;
  }

  .label {
    display: block;
    margin-bottom: 4px;
    font-weight: 500;
  }

  .input {
    display: block;
    width: 100%;
    min-height: 88px;
    padding: 8px 12px;
    border: 1px solid var(--muted);
    border-radius: 10px;
    background: var(--bg);
    color: var(--text);
    font: inherit;
    font-size: 16px; /* smaller zooms the page in on iOS */
    word-break: break-all; /* an address is one long word */
    resize: vertical;
  }

  .input[aria-invalid='true'] {
    border: 2px solid var(--danger);
  }

  .problem {
    margin: 4px 0 0;
    color: var(--danger);
    font-size: 0.9rem;
  }
</style>
