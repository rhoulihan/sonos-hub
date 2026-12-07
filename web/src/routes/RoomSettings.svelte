<script>
  // Settings › Rooms › Settings…: a room's sound and speaker settings in a sheet. They are read
  // from the room's speaker each time it opens (the hub keeps no copy) and sent as they change, so
  // the Sonos app shows them too: sliders as the volume's are (150 ms, the last value always),
  // the rest at once. The Line-in section is there only when the speaker has a line-in socket,
  // and its autoplay rows only when the hub offers autoplay (it reads them, not null).
  //
  // A change that fails is said in the sheet (a toast would be under it), and the speaker is read
  // again, so the sheet shows what it has; if that read fails too, it shows none of its values,
  // only why, with Try again. One that fails after the sheet has closed, or moved on to another
  // room, is a toast.
  import * as api from '../lib/api.js'
  import { ApiError } from '../lib/api.js'
  import { errorText, invalidFields } from '../lib/format.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import LoadError from './LoadError.svelte'
  import SettingSlider from './SettingSlider.svelte'

  // `rooms`: every room ({uuid, name}), to name this one and offer as the autoplay room.
  // `onclose`: the sheet has closed.
  let { rooms, onclose = () => {} } = $props()

  const mounted = trackMounted()

  const MAX = 30 // characters in a line-in's name, as the hub allows
  const PROBLEM = `Enter a name of 1 to ${MAX} characters`
  const CONTROL = "Names can't contain tabs or other control characters"
  const ID = 'room-settings' // one sheet in the page: its elements' ids start so

  let dialog
  let room = $state(null) // {uuid, name}: the room the sheet is for
  let settings = $state(null) // as its speaker has them; null until read
  let failed = $state('') // why they could not be read
  let error = $state('') // why the last change failed
  let pending = $state({}) // "<uuid> <setting>" -> true while that switch's change is sent
  let reads = 0 // counts reads: only the latest one's reply is shown
  let draft = $state('') // the line-in's name, as typed
  let problem = $state('') // why that name can't be used
  let saved = $state(false)
  let nameInput = $state()

  const name = $derived(rooms.find((r) => r.uuid === room?.uuid)?.name ?? room?.name ?? '')
  const autoplayKnown = $derived(
    !settings?.line_in?.autoplay_room_uuid ||
      rooms.some((r) => r.uuid === settings.line_in.autoplay_room_uuid),
  )

  /** Open the sheet for `target` ({uuid, name}) and read its settings. */
  export function open(target) {
    room = { uuid: target.uuid, name: target.name }
    settings = null
    error = ''
    pending = {}
    problem = ''
    saved = false
    dialog.showModal()
    read(true)
  }

  /** Whether the sheet is open on room `uuid`. */
  function shows(uuid) {
    return mounted() && dialog.open && room?.uuid === uuid
  }

  /** Read the room's settings: on opening (`first`), or again after a change failed. One that
   * fails leaves none of them shown (not what a failed change asked for), only why. */
  async function read(first) {
    const uuid = room.uuid
    const mine = (reads += 1)
    if (first) failed = ''
    try {
      const reply = await api.getRoomSettings(uuid)
      if (mine !== reads || !shows(uuid)) return
      settings = reply
      if (first) draft = reply.line_in?.name ?? ''
    } catch (e) {
      if (mine !== reads || !shows(uuid)) return
      settings = null
      failed = errorText(e)
      if (error === failed) error = '' // said once
    }
  }

  /** Send `changes` to room `uuid`, shown in the sheet at once if it is open on that room with
   * its settings read (a slider's last value may come after it has reopened, still reading). */
  async function change(uuid, changes) {
    if (shows(uuid) && settings) {
      error = ''
      const { line_in: lineIn, ...rest } = changes
      Object.assign(settings, rest)
      if (lineIn) Object.assign(settings.line_in, lineIn)
    }
    try {
      await api.updateRoomSettings(uuid, changes)
    } catch (e) {
      report(uuid, e)
    }
  }

  function report(uuid, e) {
    if (!shows(uuid)) {
      toast.report(e)
      return
    }
    const refused = e instanceof ApiError && e.status === 409
    error = refused ? `${name} didn't accept that setting` : errorText(e)
    read(false)
  }

  // A slider's sender, for room `uuid` whatever the sheet shows when a value goes.
  const sender = (uuid, key) => (value) => change(uuid, { [key]: value })
  const lineInSender = (uuid, key) => (value) => change(uuid, { line_in: { [key]: value } })

  /** A switch's change: sent at once, the switch off limits until it is answered. */
  async function flip(uuid, key, changes) {
    pending[`${uuid} ${key}`] = true
    await change(uuid, changes)
    delete pending[`${uuid} ${key}`]
  }

  function reset() {
    change(room.uuid, { bass: 0, treble: 0, balance: 0 })
  }

  function chooseAutoplay(event) {
    change(room.uuid, { line_in: { autoplay_room_uuid: event.currentTarget.value || null } })
  }

  /** What a 422 says is wrong with the line-in's name; '' for any other error. */
  function refusal(e) {
    if (!invalidFields(e).includes('line_in')) return ''
    const named = e.detail.filter((d) => d.loc?.[1] === 'line_in' && d.loc?.[2] === 'name')
    if (!named.length) return ''
    return named.some((d) => d.type === 'control_characters') ? CONTROL : PROBLEM
  }

  async function saveName(event) {
    event.preventDefault()
    const uuid = room.uuid
    const value = draft.trim()
    saved = false
    if (!value) {
      problem = PROBLEM
      nameInput?.focus()
      return
    }
    error = ''
    try {
      await api.updateRoomSettings(uuid, { line_in: { name: value } })
      // Gone, or reopened on the room and still reading it: the reading has the name.
      if (!(shows(uuid) && settings)) return
      settings.line_in.name = value
      draft = value
      saved = true
    } catch (e) {
      const refused = shows(uuid) && refusal(e)
      if (!refused) {
        report(uuid, e)
        return
      }
      problem = refused
      nameInput?.focus()
    }
  }

  function edited() {
    problem = ''
    saved = false
  }

  function closeOnBackdrop(event) {
    if (event.target === dialog) dialog.close() // the sheet fills the dialog: this is outside it
  }

  const signed = (v) => (v > 0 ? `+${v}` : v < 0 ? `−${-v}` : '0')
  const side = (v) => (v < 0 ? `L ${-v}` : v > 0 ? `R ${v}` : 'Centre')
  const sideText = (v) => (v < 0 ? `${-v} to the left` : v > 0 ? `${v} to the right` : 'centre')
</script>

{#snippet toggle(uuid, key, label, checked, changes)}
  <label class="row">
    <span class="row-label">{label}</span>
    <input
      class="switch"
      type="checkbox"
      role="switch"
      {checked}
      disabled={!!pending[`${uuid} ${key}`]}
      onchange={(event) => flip(uuid, key, changes(event.currentTarget.checked))}
    />
  </label>
{/snippet}

<!-- Escape and Done close it too; this is for a tap beside the sheet. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  class="sheet"
  bind:this={dialog}
  aria-labelledby="{ID}-title"
  onclick={closeOnBackdrop}
  onclose={() => onclose()}
>
  <div class="body">
    <h2 class="title" id="{ID}-title">{name} settings</h2>
    {#if failed}
      <LoadError text={failed} onretry={() => read(true)} />
    {:else if !settings}
      <p class="hint">Loading…</p>
    {:else}
      {@const uuid = room.uuid}
      <section class="section" aria-labelledby="{ID}-sound">
        <h3 class="subheading" id="{ID}-sound">Sound</h3>
        <SettingSlider
          id="{ID}-bass"
          label="Bass"
          value={settings.bass}
          min={-10}
          max={10}
          centre
          text={signed}
          onvalue={sender(uuid, 'bass')}
        />
        <SettingSlider
          id="{ID}-treble"
          label="Treble"
          value={settings.treble}
          min={-10}
          max={10}
          centre
          text={signed}
          onvalue={sender(uuid, 'treble')}
        />
        <SettingSlider
          id="{ID}-balance"
          label="Balance"
          value={settings.balance}
          min={-100}
          max={100}
          centre
          detent={5}
          text={side}
          valuetext={sideText}
          onvalue={sender(uuid, 'balance')}
        />
        <button class="secondary reset" type="button" onclick={reset}>Reset</button>
        {@render toggle(uuid, 'loudness', 'Loudness', settings.loudness, (on) => ({
          loudness: on,
        }))}
      </section>

      <section class="section" aria-labelledby="{ID}-speaker">
        <h3 class="subheading" id="{ID}-speaker">Speaker</h3>
        {@render toggle(uuid, 'status_light', 'Status light', settings.status_light, (on) => ({
          status_light: on,
        }))}
        {@render toggle(
          uuid,
          'buttons_locked',
          'Lock touch controls',
          settings.buttons_locked,
          (on) => ({ buttons_locked: on }),
        )}
      </section>

      {#if settings.line_in}
        {@const lineIn = settings.line_in}
        <!-- A hub that doesn't offer autoplay yet reads none of it: all null. -->
        {@const offersAutoplay = lineIn.autoplay_include_linked !== null}
        <section class="section" aria-labelledby="{ID}-line-in">
          <h3 class="subheading" id="{ID}-line-in">Line-in</h3>
          <form class="field" novalidate onsubmit={saveName}>
            <label class="label" for="{ID}-name">Name</label>
            <span class="name-row">
              <input
                class="input"
                id="{ID}-name"
                type="text"
                maxlength={MAX}
                autocomplete="off"
                aria-invalid={!!problem}
                aria-describedby={problem ? `${ID}-name-problem` : undefined}
                bind:value={draft}
                bind:this={nameInput}
                oninput={edited}
              />
              <button class="secondary save" type="submit">Save</button>
            </span>
            {#if problem}<p class="problem" id="{ID}-name-problem">{problem}</p>{/if}
            <p class="saved" role="status">{saved ? 'Saved' : ''}</p>
          </form>
          <SettingSlider
            id="{ID}-level"
            label="Source level"
            value={lineIn.level}
            min={1}
            max={10}
            onvalue={lineInSender(uuid, 'level')}
          />
          {#if offersAutoplay}
            <div class="field">
              <label class="label" for="{ID}-autoplay">Autoplay room</label>
              <select
                class="input"
                id="{ID}-autoplay"
                value={lineIn.autoplay_room_uuid ?? ''}
                onchange={chooseAutoplay}
              >
                <option value="">Off</option>
                {#each rooms as other (other.uuid)}
                  <option value={other.uuid}>{other.name}</option>
                {/each}
                {#if !autoplayKnown}
                  <option value={lineIn.autoplay_room_uuid}>A room not found</option>
                {/if}
              </select>
            </div>
          {/if}
          {#if offersAutoplay && lineIn.autoplay_room_uuid}
            {@render toggle(
              uuid,
              'autoplay_include_linked',
              'Include grouped rooms',
              lineIn.autoplay_include_linked,
              (on) => ({ line_in: { autoplay_include_linked: on } }),
            )}
            {@render toggle(
              uuid,
              'autoplay_volume',
              'Set the volume',
              lineIn.autoplay_volume !== null,
              (on) => ({ line_in: { autoplay_volume: on ? lineIn.autoplay_stored_volume : null } }),
            )}
            {#if lineIn.autoplay_volume !== null}
              <SettingSlider
                id="{ID}-autoplay-volume"
                label="Autoplay volume"
                value={lineIn.autoplay_volume}
                min={0}
                max={100}
                onvalue={lineInSender(uuid, 'autoplay_volume')}
              />
            {/if}
          {/if}
        </section>
      {/if}
    {/if}
    <p class="error" role="alert">{error}</p>
    <button class="done" type="button" onclick={() => dialog.close()}>Done</button>
  </div>
</dialog>

<style>
  /* A bottom sheet on a phone, a centred box from 700 px: as GroupSheet. */
  .sheet {
    position: fixed;
    top: auto;
    right: 0;
    bottom: 0;
    left: 0;
    width: 100%;
    max-width: 480px;
    max-height: 85vh;
    margin: 0 auto;
    padding: 0;
    overflow: auto;
    border: none;
    border-radius: 16px 16px 0 0;
    background: var(--surface);
    color: var(--text);
  }

  .sheet::backdrop {
    background: rgba(0, 0, 0, 0.45);
  }

  @media (min-width: 700px) {
    .sheet {
      top: 50%;
      bottom: auto;
      max-height: 80vh;
      border-radius: 16px;
      transform: translateY(-50%);
    }
  }

  .body {
    padding: 20px 16px calc(16px + env(safe-area-inset-bottom));
  }

  .title {
    margin: 0 0 8px;
    font-size: 1.2rem;
  }

  .hint {
    margin: 8px 0;
    color: var(--muted);
  }

  .section {
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
  }

  .subheading {
    margin: 4px 0 8px;
    font-size: 1rem;
    color: var(--muted);
  }

  .row {
    display: flex;
    align-items: center;
    min-height: 52px;
    cursor: pointer;
  }

  .row-label {
    flex: 1;
    font-weight: 500;
  }

  .switch {
    flex: none;
    width: 22px;
    height: 22px;
    margin: 0 0 0 12px;
  }

  .switch:disabled {
    cursor: progress;
  }

  .secondary {
    min-height: 44px;
    padding: 0 18px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: transparent;
    color: var(--text);
    font-weight: 500;
    cursor: pointer;
  }

  .secondary.reset {
    margin: 4px 0;
  }

  .field {
    margin: 8px 0;
  }

  .label {
    display: block;
    margin-bottom: 4px;
    font-weight: 500;
  }

  .name-row {
    display: flex;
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

  .secondary.save {
    flex: none;
    margin-left: 8px;
  }

  .problem {
    margin: 4px 0 0;
    color: var(--danger);
    font-size: 0.9rem;
  }

  .saved {
    min-height: 1.5em;
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 0.9rem;
  }

  .error {
    min-height: 1.5em;
    margin: 8px 0;
    color: var(--danger);
  }

  .done {
    width: 100%;
    min-height: 48px;
    border: none;
    border-radius: 10px;
    background: var(--accent);
    color: var(--accent-text);
    font-weight: 600;
    cursor: pointer;
  }
</style>
