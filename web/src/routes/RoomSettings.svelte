<script>
  // Settings › Rooms › Settings…: a room's sound and speaker settings in a sheet, a mixer's
  // "channel setup": its tape (CH <n> · <room>), knobs for bass, treble and balance, bat-handle
  // toggles for loudness, the status light and the touch controls' lock, and RESET (flat EQ); a
  // speaker with a line-in socket has a Line-in module too: a fader for its level, its name, and
  // AUTOPLAY, which opens autoplay's settings when the hub offers autoplay (it reads them, not
  // null). They are read from the room's speaker each time it opens (the hub keeps no copy) and
  // sent as they change, so the Sonos app shows them too: knobs and faders as the volume's are
  // (150 ms, the last value always), the rest at once.
  //
  // The sheet is modal, which makes the display under it inert: a knob shows its exact value on
  // itself as well as on the display, and a change that fails is said in the sheet. The speaker
  // is then read again, so the sheet shows what it has; if that read fails too, it shows none of
  // its values, only why, with Try again. One that fails after the sheet has closed, or moved on
  // to another room, is a message on the display.
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Rack from '../kit/Rack.svelte'
  import TapeLabel from '../kit/TapeLabel.svelte'
  import Toggle from '../kit/Toggle.svelte'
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
  let room = $state(null) // {uuid, name, channel}: the room the sheet is for
  let settings = $state(null) // as its speaker has them; null until read
  let failed = $state('') // why they could not be read
  let error = $state('') // why the last change failed
  let pending = $state({}) // "<uuid> <setting>" -> true while that switch's change is sent
  let reads = 0 // counts reads: only the latest one's reply is shown
  let draft = $state('') // the line-in's name, as typed
  let problem = $state('') // why that name can't be used
  let saved = $state(false)
  let nameInput = $state()
  let autoplayOpen = $state(false) // AUTOPLAY pressed: its settings show

  const name = $derived(rooms.find((r) => r.uuid === room?.uuid)?.name ?? room?.name ?? '')
  // The tape: its strip's place on Rooms, when the opener gave it, and its name.
  const tape = $derived(room?.channel ? `CH ${room.channel} · ${name}` : name)
  const autoplayKnown = $derived(
    !settings?.line_in?.autoplay_room_uuid ||
      rooms.some((r) => r.uuid === settings.line_in.autoplay_room_uuid),
  )

  /** Open the sheet for `target` ({uuid, name, channel?}) and read its settings. */
  export function open(target) {
    room = { uuid: target.uuid, name: target.name, channel: target.channel ?? null }
    settings = null
    error = ''
    pending = {}
    problem = ''
    saved = false
    autoplayOpen = false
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
   * its settings read (a knob's last value may come after it has reopened, still reading). */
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

  // A knob's or fader's sender, for room `uuid` whatever the sheet shows when a value goes.
  const sender = (uuid, key) => (value) => change(uuid, { [key]: value })
  const lineInSender = (uuid, key) => (value) => change(uuid, { line_in: { [key]: value } })

  /** A switch's change: sent at once, the switch off limits until it is answered. A failure
   * reads the speaker again, which puts the lever back. */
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
  const side = (v) => (v < 0 ? `L ${-v}` : v > 0 ? `R ${v}` : 'C')
  const sideText = (v) => (v < 0 ? `${-v} to the left` : v > 0 ? `${v} to the right` : 'centre')
  // The display's readout of a setting: "PATIO · BASS".
  const readout = (setting) => `${name.toUpperCase()} · ${setting}`
</script>

<!-- A switch: `label` printed under it, `named` its fuller name (if not `label`). -->
{#snippet toggle(uuid, key, label, named, checked, changes)}
  <Toggle
    {label}
    aria-label={named}
    {checked}
    disabled={!!pending[`${uuid} ${key}`]}
    onchange={(on) => flip(uuid, key, changes(on))}
  />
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
  <Rack label="Channel setup">
    <h2 class="spoken" id="{ID}-title">{name} settings</h2>
    <Panel>
      <div class="head">
        <!-- The heading names it for screen readers; the tape says the same. -->
        <span class="tape-box" aria-hidden="true"><TapeLabel text={tape} /></span>
        {#if settings}<Key size="sm" onclick={reset}>Reset</Key>{/if}
      </div>
      {#if settings}
        {@const uuid = room.uuid}
        <!-- Grouped in the middle: the page scrolls from beside them (they take every touch). -->
        <div class="knobs">
          <SettingSlider
            label="Bass"
            readout={readout('BASS')}
            cap="blue"
            value={settings.bass}
            min={-10}
            max={10}
            text={signed}
            onvalue={sender(uuid, 'bass')}
          />
          <SettingSlider
            label="Treble"
            readout={readout('TREBLE')}
            cap="green"
            value={settings.treble}
            min={-10}
            max={10}
            text={signed}
            onvalue={sender(uuid, 'treble')}
          />
          <SettingSlider
            label="Balance"
            readout={readout('BALANCE')}
            value={settings.balance}
            min={-100}
            max={100}
            detent={5}
            text={side}
            valuetext={sideText}
            onvalue={sender(uuid, 'balance')}
          />
        </div>
        <div class="toggles">
          {@render toggle(uuid, 'loudness', 'Loudness', undefined, settings.loudness, (on) => ({
            loudness: on,
          }))}
          {@render toggle(
            uuid,
            'status_light',
            'Light',
            'Status light',
            settings.status_light,
            (on) => ({ status_light: on }),
          )}
          {@render toggle(
            uuid,
            'buttons_locked',
            'Lock',
            'Lock touch controls',
            settings.buttons_locked,
            (on) => ({ buttons_locked: on }),
          )}
        </div>
      {:else if !failed}
        <p class="hint">Loading…</p>
      {/if}
    </Panel>
    {#if failed}
      <div class="module"><LoadError text={failed} onretry={() => read(true)} /></div>
    {/if}

    {#if settings?.line_in}
      {@const uuid = room.uuid}
      {@const lineIn = settings.line_in}
      <!-- A hub that doesn't offer autoplay yet reads none of it: all null. -->
      {@const offersAutoplay = lineIn.autoplay_include_linked !== null}
      <div class="module">
        <Panel>
          <section class="line-in" aria-labelledby="{ID}-line-in">
            <h3 class="silk" id="{ID}-line-in">Line-in</h3>
            <SettingSlider
              kind="fader"
              label="Source level"
              readout={readout('LINE IN')}
              value={lineIn.level}
              min={1}
              max={10}
              onvalue={lineInSender(uuid, 'level')}
            />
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
                <span class="save"><Key type="submit">Save</Key></span>
              </span>
              {#if problem}<p class="problem" id="{ID}-name-problem">{problem}</p>{/if}
              <p class="saved" role="status">{saved ? 'Saved' : ''}</p>
            </form>
            {#if offersAutoplay}
              <div class="keys">
                <Key
                  size="sm"
                  led="amber"
                  lit={!!lineIn.autoplay_room_uuid}
                  aria-expanded={autoplayOpen}
                  onclick={() => (autoplayOpen = !autoplayOpen)}>Autoplay</Key
                >
              </div>
              {#if autoplayOpen}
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
                {#if lineIn.autoplay_room_uuid}
                  <div class="toggles">
                    {@render toggle(
                      uuid,
                      'autoplay_include_linked',
                      'Grouped',
                      'Include grouped rooms',
                      lineIn.autoplay_include_linked,
                      (on) => ({ line_in: { autoplay_include_linked: on } }),
                    )}
                    {@render toggle(
                      uuid,
                      'autoplay_volume',
                      'Volume',
                      'Set the volume',
                      lineIn.autoplay_volume !== null,
                      (on) => ({
                        line_in: { autoplay_volume: on ? lineIn.autoplay_stored_volume : null },
                      }),
                    )}
                  </div>
                  {#if lineIn.autoplay_volume !== null}
                    <SettingSlider
                      kind="fader"
                      label="Autoplay volume"
                      readout={readout('AUTOPLAY')}
                      value={lineIn.autoplay_volume}
                      min={0}
                      max={100}
                      onvalue={lineInSender(uuid, 'autoplay_volume')}
                    />
                  {/if}
                {/if}
              {/if}
            {/if}
          </section>
        </Panel>
      </div>
    {/if}
    <p class="error" role="alert">{error}</p>
    <div class="done"><Key onclick={() => dialog.close()}>Done</Key></div>
  </Rack>
</dialog>

<style>
  /* A bottom sheet on a phone, a centred box from 700 px: a rack unit of its own, as GroupSheet. */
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
    padding: 0 0 env(safe-area-inset-bottom);
    overflow: auto;
    border: none;
    border-radius: 6px 6px 0 0;
    background: var(--panel-0);
    color: var(--text);
  }

  .sheet::backdrop {
    background: rgba(0, 0, 0, 0.6);
  }

  @media (min-width: 700px) {
    .sheet {
      top: 50%;
      bottom: auto;
      max-height: 80vh;
      padding: 0;
      border-radius: 6px;
      transform: translateY(-50%);
    }
  }

  /* Said by screen readers, not shown: the tape shows the room. */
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

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: 44px;
    padding: 6px 8px 0;
  }

  .tape-box {
    min-width: 0;
    margin-right: 8px;
  }

  .hint {
    margin: 0;
    padding: 8px 10px 12px;
    color: var(--muted);
  }

  /* Three 88 px knobs, 8 px apart, in the middle of the panel: a swipe that starts beside them
     scrolls the sheet (one on a knob turns it). */
  .knobs {
    display: grid;
    grid-template-columns: 88px 88px 88px;
    grid-gap: 8px;
    justify-content: center;
    padding: 8px 0 4px;
  }

  .toggles {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-around;
    padding: 6px 0 8px;
  }

  .module {
    margin-top: 8px;
  }

  .line-in {
    padding: 8px;
  }

  /* Silkscreened on the module. */
  .silk {
    margin: 0 2px 2px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.14em;
    text-transform: uppercase;
  }

  .field {
    margin: 8px 0 0;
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

  .name-row {
    display: flex;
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

  .save {
    display: flex;
    flex: none;
    margin-left: 8px;
  }

  .problem {
    margin: 4px 2px 0;
    color: var(--danger);
    font-size: 0.9rem;
  }

  .saved {
    min-height: 1.5em;
    margin: 4px 2px 0;
    color: var(--muted);
    font-size: 0.9rem;
  }

  .keys {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    grid-gap: 6px;
    margin-top: 4px;
  }

  .error {
    min-height: 1.5em;
    margin: 8px 2px;
    color: var(--danger);
  }

  .done {
    display: grid;
    padding-bottom: 4px;
  }
</style>
