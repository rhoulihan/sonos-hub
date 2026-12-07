<script>
  // Discover speakers, set up rooms, the household's Sonos alarms, connect Spotify, and the hub's
  // radio stations: add, edit and delete them. `live` is the hub's live state, for the rooms.
  import { onMount } from 'svelte'
  import * as api from '../lib/api.js'
  import { errorText, invalidFields, plural } from '../lib/format.js'
  import { trackMounted } from '../lib/mounted.js'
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
  let editButtons = $state({}) // station id -> its Edit button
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

  onMount(load)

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
</script>

<h1 class="heading" tabindex="-1">Settings</h1>

<section class="section">
  <h2 class="subheading">Speakers</h2>
  <p class="hint">Run Discover after adding a speaker, or when one has a new address.</p>
  <button
    class="primary"
    type="button"
    aria-disabled={discovering}
    onclick={discover}
  >
    {#if discovering}<span class="spinner" aria-hidden="true"></span>{/if}
    Discover speakers
  </button>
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
    <ul class="speakers" aria-label="Speakers found">
      {#each found as speaker (speaker.uuid)}
        <li class="speaker">
          <span class="speaker-name">{speaker.name}</span>
          <span class="meta">{speaker.model} · {speaker.ip}</span>
        </li>
      {/each}
    </ul>
  {/if}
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
    <ul class="stations" aria-labelledby="stations-heading">
      {#each stations as station (station.id)}
        <li class="station">
          <span class="logo-box"><Art src={station.logo_url} glyph="radio" /></span>
          <span class="station-text">
            <span class="station-name">{station.name}</span>
            <span class="meta">{station.url}</span>
          </span>
          <button
            class="secondary edit"
            type="button"
            aria-label="Edit {station.name}"
            bind:this={editButtons[station.id]}
            onclick={() => edit(station)}
          >
            Edit
          </button>
          <Confirm
            label="Delete"
            name="Delete {station.name}"
            question="Delete {station.name}?"
            action="Delete"
            onconfirm={() => remove(station)}
          />
        </li>
      {/each}
    </ul>
  {/if}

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
    <div class="buttons">
      <button class="primary" type="submit">{editing ? 'Save' : 'Add station'}</button>
      {#if editing}
        <button class="secondary cancel" type="button" onclick={stopEditing}>Cancel</button>
      {/if}
    </div>
  </form>
</section>

<style>
  .section {
    margin-bottom: 32px;
  }

  .subheading {
    font-size: 1.25rem;
  }

  .hint {
    margin: 8px 0;
    color: var(--muted);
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

  .found {
    margin: 12px 0 4px;
    font-weight: 600;
  }

  .speakers,
  .stations {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .speaker {
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
  }

  .speaker-name,
  .station-name {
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

  /* Delete's question wraps onto a line of its own. */
  .station {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
  }

  .logo-box {
    position: relative;
    flex: none;
    width: 48px;
    height: 48px;
    margin-right: 12px;
  }

  .station-text {
    flex: 1 1 0;
    min-width: 0;
    margin-right: 8px;
  }

  .secondary.edit {
    margin-right: 8px;
  }

  .form {
    max-width: 480px;
    margin-top: 16px;
    padding: 16px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
  }

  .form-heading {
    font-size: 1.1rem;
  }

  .field {
    margin-bottom: 12px;
  }

  .label {
    display: block;
    margin-bottom: 4px;
    font-weight: 500;
  }

  .input {
    display: block;
    width: 100%;
    min-height: 44px;
    padding: 8px 12px;
    border: 1px solid var(--muted);
    border-radius: 10px;
    background: var(--bg);
    color: var(--text);
    font: inherit;
    font-size: 16px; /* smaller zooms the page in on iOS */
  }

  .input[aria-invalid='true'] {
    border: 2px solid var(--danger);
  }

  .problem {
    margin: 4px 0 0;
    color: var(--danger);
    font-size: 0.9rem;
  }

  .buttons {
    margin-top: 16px;
  }

  .secondary.cancel {
    margin-left: 8px;
  }
</style>
