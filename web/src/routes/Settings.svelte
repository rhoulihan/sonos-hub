<script>
  // Setup: a rack of modules. Discover speakers; set up rooms (RoomNames); the household's Sonos
  // alarms; connect Spotify; the hub's radio stations, to add, edit and delete; the display's
  // TEMPO LOOKUP (the hub's own setting: whether it sends a song's title and artist to Deezer for
  // its tempo), CONTRAST BOOST and ICON KEYS (this device's own: sharper cover art; symbols
  // instead of words on the keys), and INSTALL (the app on this device, without the browser
  // around it: lib/install.svelte.js); and about the hub.
  // `live` is the hub's live state, for the rooms.
  import { onMount } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Rack from '../kit/Rack.svelte'
  import TapeLabel from '../kit/TapeLabel.svelte'
  import Toggle from '../kit/Toggle.svelte'
  import * as api from '../lib/api.js'
  import { errorText, invalidFields, plural } from '../lib/format.js'
  import { install } from '../lib/install.svelte.js'
  import { trackMounted } from '../lib/mounted.js'
  import { prefs } from '../lib/prefs.svelte.js'
  import { toast } from '../lib/toast.svelte.js'
  import Alarms from './Alarms.svelte'
  import Art from './Art.svelte'
  import Confirm from './Confirm.svelte'
  import LoadError from './LoadError.svelte'
  import RoomNames from './RoomNames.svelte'
  import SpotifyConnect from './SpotifyConnect.svelte'

  let { live } = $props()

  // A reply that ends after the page has gone is only reported: nothing is read or focused.
  const mounted = trackMounted()

  /** An attachment: `node` is elements[key] while it is drawn. */
  const keep = (elements, key) => (node) => {
    elements[key] = node
    return () => {
      if (elements[key] === node) delete elements[key]
    }
  }

  // -- discover ------------------------------------------------------------

  let discovering = $state(false)
  let found = $state(null) // the speakers the last Discover found, by name

  async function discover() {
    if (discovering) return
    discovering = true
    try {
      const reply = await api.discover()
      found = [...reply.found].sort((a, b) => a.name.localeCompare(b.name) || a.ip.localeCompare(b.ip))
    } catch (error) {
      toast.report(error)
    } finally {
      discovering = false
    }
  }

  // -- stations ------------------------------------------------------------

  const URL_PROBLEM = 'Enter a URL that starts with http:// or https://'
  // The form's fields, keyed as the hub names them in a station and in a 422.
  const FIELDS = [
    { key: 'name', label: 'Name', type: 'text', problem: 'Enter a name' },
    { key: 'url', label: 'Stream URL', type: 'url', problem: URL_PROBLEM },
    {
      key: 'logo_url',
      label: 'Logo URL (optional)',
      type: 'url',
      problem: `${URL_PROBLEM}, or leave it empty`,
    },
  ]
  const BLANK = { name: '', url: '', logo_url: '' }

  let stations = $state(null) // null until read
  let failed = $state('') // why they could not be read
  let form = $state({ ...BLANK })
  let editing = $state(null) // the station in the form, or null when adding one
  let invalid = $state([]) // the fields the hub refused
  let saving = false
  let inputs = $state({}) // field key -> its <input>
  const editButtons = {} // station id -> its Edit key
  let stationsHeading

  async function load() {
    try {
      stations = await api.getStations()
      failed = ''
    } catch (error) {
      stations = null
      failed = errorText(error)
    }
  }

  function reset() {
    editing = null
    form = { ...BLANK }
    invalid = []
  }

  function edit(station) {
    editing = station
    form = { name: station.name, url: station.url, logo_url: station.logo_url ?? '' }
    invalid = []
    inputs.name.focus()
  }

  function stopEditing() {
    const button = editButtons[editing.id]
    reset()
    button?.focus()
  }

  async function save(event) {
    event.preventDefault()
    if (saving) return
    saving = true
    // The hub refuses whitespace in a URL; an empty logo URL is no logo (null, never "").
    const station = {
      name: form.name.trim(),
      url: form.url.trim(),
      logo_url: form.logo_url.trim() || null,
    }
    try {
      if (editing) await api.updateStation(editing.id, station)
      else await api.addStation(station)
      toast.show(`${editing ? 'Saved' : 'Added'} ${station.name}`)
      reset()
      if (mounted()) await load()
    } catch (error) {
      const refused = invalidFields(error)
      invalid = FIELDS.map((f) => f.key).filter((key) => refused.includes(key))
      if (!invalid.length) toast.report(error)
      else if (mounted()) inputs[invalid[0]].focus()
    } finally {
      saving = false
    }
  }

  async function remove(station) {
    try {
      await api.deleteStation(station.id)
      toast.show(`Deleted ${station.name}`)
    } catch (error) {
      toast.report(error)
    }
    if (!mounted()) return
    if (editing?.id === station.id) reset()
    await load()
    if (mounted()) stationsHeading.focus()
  }

  // -- the display: tempo lookup ---------------------------------------------

  let tempo = $state(null) // the hub's tempo_lookup; null until read
  let tempoFailed = $state('') // why it could not be read
  let tempoSending = $state(false)

  async function loadSettings() {
    try {
      const settings = await api.getSettings()
      tempo = settings.tempo_lookup
      secureUrl = settings.secure_url ?? null
      tempoFailed = ''
    } catch (error) {
      tempo = null
      tempoFailed = errorText(error)
    }
  }

  /** TEMPO LOOKUP flipped: sent at once, the switch off limits until it is answered; refused, it
   * flips back and the display says why. */
  async function setTempo(on) {
    tempo = on
    tempoSending = true
    try {
      await api.patchSettings({ tempo_lookup: on })
    } catch (error) {
      if (mounted()) tempo = !on
      toast.report(error)
    } finally {
      tempoSending = false
    }
  }

  // -- the display: install ---------------------------------------------------

  let secureUrl = $state(null) // the hub's secure address, once read; null: it has none
  const installing = $derived(install.state(secureUrl))
  const INSTALL_NOTES = {
    installed: 'Installed on this device',
    link: 'Installing uses the secure address',
    insecure: 'Installing needs an https address',
    prompt: 'Opens as an app, no browser bars',
    ios: 'Tap Share, then Add to Home Screen',
    'mac-safari': 'File › Add to Dock',
    menu: 'Install from the browser menu',
    other: 'Open in Chrome or Edge to install',
  }

  // -- about -----------------------------------------------------------------

  let version = $state(null) // the hub's, once read: left out if it can't be

  async function loadVersion() {
    try {
      version = (await api.getHealth()).version
    } catch {
      version = null
    }
  }

  onMount(() => {
    load()
    loadSettings()
    loadVersion()
  })
</script>

<Rack label="Setup">
  <h1 class="heading" tabindex="-1">Settings</h1>

  <section class="section">
    <h2 class="subheading">Speakers</h2>
    <Panel>
      <div class="module">
        <p class="hint">Run Discover after adding a speaker, or when one has a new address.</p>
        <div class="keys">
          <Key
            led="amber"
            lit={discovering}
            aria-disabled={discovering}
            icon="discover"
            onclick={discover}
          >
            Discover speakers
          </Key>
        </div>
        <div class="status" role="status">
          {#if discovering}
            <p class="hint">Looking for speakers… this can take a few seconds.</p>
          {:else if found}
            <p class="found">Found {plural(found.length, 'speaker')}</p>
            {#if found.length === 0}
              <p class="hint">Check that the hub is on the same network as the speakers.</p>
            {/if}
          {/if}
        </div>
        {#if found?.length && !discovering}
          <ul class="list" aria-label="Speakers found">
            {#each found as speaker (speaker.uuid)}
              <li class="row">
                <span class="row-text">
                  <span class="row-name"><TapeLabel text={speaker.name} /></span>
                  <span class="meta">{speaker.model} · {speaker.ip}</span>
                </span>
              </li>
            {/each}
          </ul>
        {/if}
      </div>
    </Panel>
  </section>

  <section class="section">
    <h2 class="subheading">Rooms</h2>
    <RoomNames {live} />
  </section>

  <section class="section">
    <Alarms {live} />
  </section>

  <section class="section">
    <h2 class="subheading">Spotify</h2>
    <SpotifyConnect />
  </section>

  <section class="section">
    <h2 class="subheading" id="stations-heading" tabindex="-1" bind:this={stationsHeading}>
      Radio stations
    </h2>

    {#if failed}
      <LoadError text={failed} onretry={load} />
    {:else if !stations}
      <p class="hint">Loading…</p>
    {:else if stations.length === 0}
      <p class="hint">No radio stations yet. Add one below.</p>
    {:else}
      <Panel>
        <ul class="list" aria-labelledby="stations-heading">
          {#each stations as station (station.id)}
            <li class="row station">
              <span class="logo-box"><Art src={station.logo_url} glyph="radio" /></span>
              <span class="row-text">
                <span class="row-name">{station.name}</span>
                <span class="meta">{station.url}</span>
              </span>
              <span class="row-keys">
                <span class="slot">
                  <Key
                    size="sm"
                    label="Edit {station.name}"
                    icon="edit"
                    {@attach keep(editButtons, station.id)}
                    onclick={() => edit(station)}>Edit</Key
                  >
                </span>
                <span class="slot delete">
                  <Confirm
                    label="Delete"
                    name="Delete {station.name}"
                    question="Delete {station.name}?"
                    action="Delete"
                    icon="trash"
                    onconfirm={() => remove(station)}
                  />
                </span>
              </span>
            </li>
          {/each}
        </ul>
      </Panel>
    {/if}

    <div class="form-box">
      <Panel>
        <form class="form" novalidate aria-labelledby="form-heading" onsubmit={save}>
          <h3 class="form-heading" id="form-heading">
            {editing ? `Edit ${editing.name}` : 'Add a station'}
          </h3>
          {#each FIELDS as field (field.key)}
            {@const bad = invalid.includes(field.key)}
            <div class="field">
              <label class="label" for="station-{field.key}">{field.label}</label>
              <input
                class="input"
                id="station-{field.key}"
                type={field.type}
                autocomplete="off"
                autocapitalize={field.type === 'url' ? 'off' : undefined}
                spellcheck={field.type === 'url' ? 'false' : undefined}
                aria-invalid={bad}
                aria-describedby={bad ? `station-${field.key}-problem` : undefined}
                bind:value={form[field.key]}
                bind:this={inputs[field.key]}
              />
              {#if bad}<p class="problem" id="station-{field.key}-problem">{field.problem}</p>{/if}
            </div>
          {/each}
          <div class="form-keys">
            <Key type="submit" icon={editing ? 'check' : 'add'}>
              {editing ? 'Save' : 'Add station'}
            </Key>
            {#if editing}
              <Key icon="close" onclick={stopEditing}>Cancel</Key>
            {/if}
          </div>
        </form>
      </Panel>
    </div>
  </section>

  <section class="section">
    <h2 class="subheading" id="display-heading">Display</h2>
    {#if tempoFailed}
      <LoadError text={tempoFailed} onretry={loadSettings} />
    {:else if tempo === null}
      <p class="hint">Loading…</p>
    {:else}
      <Panel>
        <div class="module setting">
          <Toggle
            label="Tempo lookup"
            aria-describedby="tempo-note"
            checked={tempo}
            disabled={tempoSending}
            onchange={setTempo}
          />
          <p class="note" id="tempo-note">Sends title and artist to Deezer</p>
        </div>
      </Panel>
    {/if}
    <!-- This device's own: there whether or not the hub's settings could be read. -->
    <div class="setting-box">
      <Panel>
        <div class="module setting">
          <Toggle
            label="Contrast boost"
            aria-describedby="boost-note"
            checked={prefs.contrastBoost}
            onchange={(on) => prefs.setContrastBoost(on)}
          />
          <p class="note" id="boost-note">Sharper cover art on this screen</p>
        </div>
      </Panel>
    </div>
    <div class="setting-box">
      <Panel>
        <div class="module setting">
          <Toggle
            label="Icon keys"
            aria-describedby="icons-note"
            checked={prefs.iconKeys}
            onchange={(on) => prefs.setIconKeys(on)}
          />
          <p class="note" id="icons-note">Symbols instead of words on the keys</p>
        </div>
      </Panel>
    </div>
    <!-- This device's own too: what INSTALL does depends on the browser. -->
    <div class="setting-box">
      <Panel>
        <div class="module setting">
          {#if installing === 'link'}
            <Key href="{secureUrl}/#/settings" icon="install" aria-describedby="install-note">
              Install
            </Key>
          {:else if installing === 'installed'}
            <Key disabled icon="check" aria-describedby="install-note">Installed</Key>
          {:else}
            <Key
              disabled={installing !== 'prompt'}
              aria-disabled={install.busy}
              icon="install"
              aria-describedby="install-note"
              onclick={() => install.prompt()}
            >
              Install
            </Key>
          {/if}
          <p class="note" id="install-note">{INSTALL_NOTES[installing]}</p>
        </div>
      </Panel>
    </div>
  </section>

  <section class="section">
    <h2 class="subheading">About</h2>
    <Panel>
      <div class="module">
        <p class="about">Sonos Hub{version ? ` ${version}` : ''}</p>
        <p class="hint">A self-hosted web remote for Sonos S1. MIT licence.</p>
      </div>
    </Panel>
  </section>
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

  /* Each module as wide as a list gets (--list-width), at the left: on a wide screen a row's
     keys stay near its name. */
  .section {
    max-width: var(--list-width);
    margin-top: 16px;
  }

  /* A module's name, silkscreened above it. */
  .subheading {
    margin: 0 2px 6px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.16em;
    text-transform: uppercase;
  }

  .module {
    padding: 10px;
  }

  .hint {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  .keys {
    display: flex;
  }

  .found {
    margin: 12px 2px 4px;
    font-weight: 600;
  }

  .list {
    margin: 0;
    padding: 0 10px;
    list-style: none;
  }

  .row {
    display: flex;
    align-items: center;
    min-height: 44px;
    padding: 6px 0;
    border-bottom: 1px solid #000;
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  .row:last-child {
    border-bottom: 0;
    box-shadow: none;
  }

  /* Delete's question wraps onto a line of its own. */
  .row.station {
    flex-wrap: wrap;
  }

  .row-text {
    flex: 1 1 0;
    min-width: 0;
  }

  .row-name {
    display: block;
    font-weight: 600;
  }

  .meta {
    display: block;
    overflow: hidden;
    color: var(--muted);
    font-size: 0.9rem;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .logo-box {
    position: relative;
    flex: none;
    width: 44px;
    height: 44px;
    margin-right: 10px;
    box-shadow: 0 0 0 2px #000;
  }

  .row-keys {
    display: flex;
    flex: 0 1 auto;
    flex-wrap: wrap;
    justify-content: flex-end;
    max-width: 100%;
    margin-left: 8px;
  }

  .slot {
    display: flex;
  }

  .slot.delete {
    flex: 0 1 auto;
    max-width: 100%;
    margin-left: 6px;
  }

  .form-box {
    max-width: 480px;
    margin-top: 12px;
  }

  .form {
    padding: 10px;
  }

  .form-heading {
    margin: 0 2px 8px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }

  .field {
    margin-bottom: 12px;
  }

  .label {
    display: block;
    margin: 0 2px 4px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
  }

  .input {
    display: block;
    width: 100%;
    min-height: 44px;
    padding: 8px 12px;
    border: 0;
    border-radius: 4px;
    background: var(--well);
    box-shadow: inset 0 1px 3px #000;
    color: var(--text);
    font: inherit;
    font-size: 16px; /* smaller zooms the page in on iOS */
  }

  .input[aria-invalid='true'] {
    box-shadow:
      inset 0 1px 3px #000,
      0 0 0 2px var(--danger);
  }

  .problem {
    margin: 4px 2px 0;
    color: var(--danger);
    font-size: 0.9rem;
  }

  .form-keys {
    display: grid;
    grid-template-columns: auto auto;
    grid-gap: 8px;
    justify-content: start;
    margin-top: 16px;
  }

  .setting-box {
    margin-top: 12px;
  }

  /* The switch, and what it does beside it. */
  .setting {
    display: flex;
    align-items: center;
  }

  .note {
    margin: 0 0 0 12px;
    color: var(--muted);
  }

  .about {
    margin: 0 2px 4px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }
</style>
