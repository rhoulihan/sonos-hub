<script>
  // A channel strip's room controls: what CONTROLS slides open inside the strip (RoomCard), a
  // mixer's channel setup. With several rooms in the strip's group, a row of room keys picks the
  // room adjusted, starting on the first in the strip's order (its coordinator); a room on its
  // own has no row. Then the room's name and RESET (flat EQ), knobs for bass, treble and balance,
  // and bat-handle toggles for loudness, the status light and the touch controls' lock; a speaker
  // with a line-in socket has a Line-in section too: a fader for its level, its name, and
  // AUTOPLAY, which opens autoplay's settings when the hub offers autoplay (it reads them, not
  // null). They are read from the room's speaker when the panel opens and when another room is
  // picked (the hub keeps no copy), and sent as they change, so the Sonos app shows them too:
  // knobs and faders as the volume's are (150 ms, the last value always), the rest at once.
  //
  // Nothing is modal: the display stays in sight and shows each knob's value as it turns (the knob
  // shows it too). A change that fails is said in the panel, and the speaker is read again, so the
  // panel shows what it has; if that read fails too, it shows none of its values, only why, with
  // Try again. One that fails once the panel is closing (`active` false), or has moved on to
  // another room, is a message on the display.
  import { untrack } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Toggle from '../kit/Toggle.svelte'
  import * as api from '../lib/api.js'
  import { ApiError } from '../lib/api.js'
  import { errorText, invalidFields } from '../lib/format.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import LoadError from './LoadError.svelte'
  import SettingSlider from './SettingSlider.svelte'

  // `rooms`: every room ({uuid, name}), to offer as the autoplay room. `choices`: the strip's
  // rooms, its coordinator first, to pick from. `active`: the panel is open, not sliding closed.
  let { rooms, choices, active = true } = $props()

  const mounted = trackMounted()

  const MAX = 30 // characters in a line-in's name, as the hub allows
  const PROBLEM = `Enter a name of 1 to ${MAX} characters`
  const CONTROL = "Names can't contain tabs or other control characters"
  const ID = $props.id() // a strip closing while another opens: two panels in the page

  let uuid = $state(null) // the room adjusted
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

  const name = $derived(choices.find((r) => r.uuid === uuid)?.name ?? '')
  const autoplayKnown = $derived(
    !settings?.line_in?.autoplay_room_uuid ||
      rooms.some((r) => r.uuid === settings.line_in.autoplay_room_uuid),
  )

  pick(untrack(() => choices[0].uuid))

  // The room adjusted gone from the strip's group: back to its first room.
  $effect(() => {
    if (!choices.some((r) => r.uuid === uuid)) untrack(() => pick(choices[0].uuid))
  })

  /** Adjust room `next`: its settings are read afresh. */
  function pick(next) {
    uuid = next
    settings = null
    error = ''
    pending = {}
    problem = ''
    saved = false
    autoplayOpen = false
    read(true)
  }

  /** Whether the panel is open on room `target`. */
  function shows(target) {
    return mounted() && active && uuid === target
  }

  /** Read the room's settings: on picking it (`first`), or again after a change failed. One that
   * fails leaves none of them shown (not what a failed change asked for), only why. */
  async function read(first) {
    const target = uuid
    const mine = (reads += 1)
    if (first) failed = ''
    try {
      const reply = await api.getRoomSettings(target)
      if (mine !== reads || !shows(target)) return
      settings = reply
      if (first) draft = reply.line_in?.name ?? ''
    } catch (e) {
      if (mine !== reads || !shows(target)) return
      settings = null
      failed = errorText(e)
      if (error === failed) error = '' // said once
    }
  }

  /** Send `changes` to room `target`, shown in the panel at once if it is open on that room with
   * its settings read. */
  async function change(target, changes) {
    if (shows(target) && settings) {
      error = ''
      const { line_in: lineIn, ...rest } = changes
      Object.assign(settings, rest)
      if (lineIn) Object.assign(settings.line_in, lineIn)
    }
    try {
      await api.updateRoomSettings(target, changes)
    } catch (e) {
      report(target, e)
    }
  }

  function report(target, e) {
    if (!shows(target)) {
      toast.report(e)
      return
    }
    const refused = e instanceof ApiError && e.status === 409
    error = refused ? `${name} didn't accept that setting` : errorText(e)
    read(false)
  }

  // A knob's or fader's sender, for room `target` whatever the panel shows when a value goes.
  const sender = (target, key) => (value) => change(target, { [key]: value })
  const lineInSender = (target, key) => (value) => change(target, { line_in: { [key]: value } })

  /** A switch's change: sent at once, the switch off limits until it is answered. A failure
   * reads the speaker again, which puts the lever back. */
  async function flip(target, key, changes) {
    pending[`${target} ${key}`] = true
    await change(target, changes)
    delete pending[`${target} ${key}`]
  }

  function reset() {
    change(uuid, { bass: 0, treble: 0, balance: 0 })
  }

  function chooseAutoplay(event) {
    change(uuid, { line_in: { autoplay_room_uuid: event.currentTarget.value || null } })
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
    const target = uuid
    const value = draft.trim()
    saved = false
    if (!value) {
      problem = PROBLEM
      nameInput?.focus()
      return
    }
    error = ''
    try {
      await api.updateRoomSettings(target, { line_in: { name: value } })
      // Gone, closing, or moved on: the next reading has the name.
      if (!(shows(target) && settings)) return
      settings.line_in.name = value
      draft = value
      saved = true
    } catch (e) {
      const refused = shows(target) && refusal(e)
      if (!refused) {
        report(target, e)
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

  const signed = (v) => (v > 0 ? `+${v}` : v < 0 ? `−${-v}` : '0')
  const side = (v) => (v < 0 ? `L ${-v}` : v > 0 ? `R ${v}` : 'C')
  const sideText = (v) => (v < 0 ? `${-v} to the left` : v > 0 ? `${v} to the right` : 'centre')
  // The display's readout of a setting: "PATIO · BASS".
  const readout = (setting) => `${name.toUpperCase()} · ${setting}`
</script>

<!-- A switch: `label` printed under it, `named` its fuller name (if not `label`). -->
{#snippet toggle(target, key, label, named, checked, changes)}
  <Toggle
    {label}
    aria-label={named}
    {checked}
    disabled={!!pending[`${target} ${key}`]}
    onchange={(on) => flip(target, key, changes(on))}
  />
{/snippet}

<div class="controls">
  {#if choices.length > 1}
    <div class="picker" role="group" aria-label="Room to adjust">
      {#each choices as choice (choice.uuid)}
        <Key
          size="sm"
          led="amber"
          lit={choice.uuid === uuid}
          pressed={choice.uuid === uuid}
          onclick={() => choice.uuid !== uuid && pick(choice.uuid)}>{choice.name}</Key
        >
      {/each}
    </div>
  {/if}

  <div class="head">
    <span class="room">{name}</span>
    {#if settings}<Key size="sm" icon="reset" onclick={reset}>Reset</Key>{/if}
  </div>

  <!-- Drawn afresh for each room: a knob's sender goes to the room it was made for. -->
  {#key uuid}
    {#if settings}
      {@const target = uuid}
      <div class="knobs">
        <SettingSlider
          label="Bass"
          readout={readout('BASS')}
          cap="blue"
          value={settings.bass}
          min={-10}
          max={10}
          text={signed}
          onvalue={sender(target, 'bass')}
        />
        <SettingSlider
          label="Treble"
          readout={readout('TREBLE')}
          cap="green"
          value={settings.treble}
          min={-10}
          max={10}
          text={signed}
          onvalue={sender(target, 'treble')}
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
          onvalue={sender(target, 'balance')}
        />
      </div>
      <div class="toggles">
        {@render toggle(target, 'loudness', 'Loudness', undefined, settings.loudness, (on) => ({
          loudness: on,
        }))}
        {@render toggle(
          target,
          'status_light',
          'Light',
          'Status light',
          settings.status_light,
          (on) => ({ status_light: on }),
        )}
        {@render toggle(
          target,
          'buttons_locked',
          'Lock',
          'Lock touch controls',
          settings.buttons_locked,
          (on) => ({ buttons_locked: on }),
        )}
      </div>
    {:else if failed}
      <div class="failed"><LoadError text={failed} onretry={() => read(true)} /></div>
    {:else}
      <p class="hint">Loading…</p>
    {/if}

    {#if settings?.line_in}
      {@const target = uuid}
      {@const lineIn = settings.line_in}
      <!-- A hub that doesn't offer autoplay yet reads none of it: all null. -->
      {@const offersAutoplay = lineIn.autoplay_include_linked !== null}
      <section class="line-in" aria-labelledby="{ID}-line-in">
        <h3 class="silk" id="{ID}-line-in">Line-in</h3>
        <SettingSlider
          kind="fader"
          label="Source level"
          readout={readout('LINE IN')}
          value={lineIn.level}
          min={1}
          max={10}
          onvalue={lineInSender(target, 'level')}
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
            <span class="save"><Key type="submit" icon="check">Save</Key></span>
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
              icon="autoplay"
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
                  target,
                  'autoplay_include_linked',
                  'Grouped',
                  'Include grouped rooms',
                  lineIn.autoplay_include_linked,
                  (on) => ({ line_in: { autoplay_include_linked: on } }),
                )}
                {@render toggle(
                  target,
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
                  onvalue={lineInSender(target, 'autoplay_volume')}
                />
              {/if}
            {/if}
          {/if}
        {/if}
      </section>
    {/if}
  {/key}
  <p class="error" role="alert">{error}</p>
</div>

<style>
  /* Under the strip's keys, across the strip: a rule, then its rows. Three 88 px knobs fit at
     320 px (the strip is 268 px wide there). */
  .controls {
    padding: 8px 0 6px;
    border-top: 1px solid #000;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  /* The rooms of the group, each a key: wrapping when they don't fit. */
  .picker {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(72px, 1fr));
    grid-gap: 6px;
    padding: 0 10px 8px;
  }

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: 44px;
    padding: 0 10px;
  }

  /* The room adjusted, silkscreened. */
  .room {
    min-width: 0;
    margin-right: 8px;
    overflow: hidden;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-overflow: ellipsis;
    text-transform: uppercase;
    white-space: nowrap;
  }

  .hint {
    margin: 0;
    padding: 8px 10px 12px;
    color: var(--muted);
  }

  .failed {
    padding: 0 10px;
  }

  /* Three 88 px knobs side by side, in the middle: a swipe that starts beside them scrolls the
     page (one on a knob turns it). */
  .knobs {
    display: grid;
    grid-template-columns: 88px 88px 88px;
    grid-gap: 8px;
    justify-content: center;
    padding: 4px 0;
  }

  @media (max-width: 359px) {
    .knobs {
      grid-gap: 2px;
    }
  }

  .toggles {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-around;
    padding: 6px 0 2px;
  }

  .line-in {
    margin-top: 4px;
    padding: 8px 10px 0;
    border-top: 1px solid #000;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  /* Silkscreened on the strip. */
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
    min-width: 0;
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

  /* Room kept for a line, so the controls don't jump when one shows. */
  .error {
    min-height: 1.5em;
    margin: 0 12px;
    color: var(--danger);
  }
</style>
