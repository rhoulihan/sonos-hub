<script>
  // Settings › Alarms: the household's Sonos alarms. The speakers keep them, and they go off even
  // when the hub is off; the hub keeps no copy, so they are read each time the page opens, and the
  // Sonos app shows the same ones. Each has a bat-handle switch (on or off, sent at once, changing
  // nothing else), EDIT, which reads the alarms again and opens the form with it as it is now, and
  // DELETE, once confirmed. ADD ALARM opens the form for a new one: its days are keys with LEDs,
  // lit on the days it goes off, its volume a fader. One set
  // in the Sonos app in a way the hub can't read is not listed, so it can't be changed here: a
  // note says how many there are.
  //
  // The form's music is the Sonos chime, the room's own queue, a Sonos Favorite or one of the
  // hub's radio stations; the favorites and stations are read as it opens. An alarm's own music is
  // offered even before they are read, and music set in the Sonos app that the hub has no name
  // for ('other') is kept unless other music is chosen. The form is in the page, below the list,
  // as the stations' is; while it is open, Add alarm is not.
  import { onMount, tick } from 'svelte'
  import Fader from '../kit/Fader.svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Toggle from '../kit/Toggle.svelte'
  import {
    DAY_NAMES,
    WEEK,
    WEEKDAYS,
    WEEKENDS,
    daysText,
    durationText,
    sourceBody,
    sourceText,
    sourceValue,
  } from '../lib/alarms.js'
  import * as api from '../lib/api.js'
  import { ApiError } from '../lib/api.js'
  import { errorText, invalidFields, plural } from '../lib/format.js'
  import { roomsByName } from '../lib/groups.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Confirm from './Confirm.svelte'
  import LoadError from './LoadError.svelte'

  let { live } = $props()

  // A reply that ends after the page has gone is only reported: nothing is read or focused.
  const mounted = trackMounted()

  const UNKNOWN_ROOM = 'A room not found'
  // How long an alarm plays, as the form offers it: 'HH:MM', or '' until it is stopped.
  const DURATIONS = ['00:15', '00:30', '00:45', '01:00', '01:30', '02:00', '03:00', '04:00']
  // What the hub may refuse in the form (422), by field, said for that field.
  const PROBLEMS = {
    start: 'Enter a time from 00:00 to 23:59',
    room_uuid: 'Choose a room',
    source: 'Choose other music: that is no longer there',
  }
  const GONE = 'That alarm is gone: it was deleted elsewhere'
  const REFUSED = "The speakers didn't take that alarm: is another set for that room at that time?"

  const rooms = $derived(live.state ? roomsByName(live.state) : [])

  let alarms = $state(null) // as the speakers have them; null until read
  let unreadable = $state(0) // how many more the hub can't read: neither shown nor changed
  let failed = $state('') // why they could not be read
  let pending = $state({}) // alarm id -> true while its switch's change is sent

  let form = $state(null) // the form's values while it is open, else null
  let editing = $state(null) // the alarm in the form, or null for a new one
  let invalid = $state([]) // the fields that can't be used, as the hub names them
  let saving = false
  let favorites = $state(null) // the form's choices, null until read
  let stations = $state(null)
  let choicesFailed = $state('') // why some could not be read
  let heading
  let addButton = null // Add alarm, while it is drawn
  const editButtons = {} // alarm id -> its Edit key
  let fields = $state({}) // field key -> its element

  /** An attachment: `node` is elements[key] while it is drawn. */
  const keep = (elements, key) => (node) => {
    elements[key] = node
    return () => {
      if (elements[key] === node) delete elements[key]
    }
  }
  const keepAdd = (node) => {
    addButton = node
    return () => {
      if (addButton === node) addButton = null
    }
  }

  const roomName = (uuid) => live.state?.rooms[uuid]?.name ?? UNKNOWN_ROOM
  const where = (alarm) => `${alarm.start} in ${roomName(alarm.room_uuid)}`

  async function load() {
    try {
      const reply = await api.getAlarms()
      alarms = reply.alarms
      unreadable = reply.unreadable
      failed = ''
    } catch (error) {
      alarms = null
      failed = errorText(error)
    }
  }

  onMount(load)

  /** Read the alarms again after one has gone: focus left on nothing goes to the heading. */
  async function reread() {
    await load()
    if (mounted() && document.activeElement === document.body) heading.focus()
  }

  /** A failed change: an alarm gone meanwhile is read again, one refused said so. */
  function report(error) {
    if (error instanceof ApiError && error.error === 'unknown_item') {
      toast.show(GONE)
      if (mounted()) reread()
    } else if (error instanceof ApiError && error.status === 409) {
      toast.show(REFUSED)
    } else {
      toast.report(error)
    }
  }

  /** The switch: turn `alarm` on or off. Only that is sent: the hub changes the speakers' alarm
   * as it is now, so what the Sonos app changed since this page read it stays. */
  async function turn(alarm, on) {
    pending[alarm.id] = true
    alarm.enabled = on
    try {
      await api.setAlarmEnabled(alarm.id, on)
    } catch (error) {
      alarm.enabled = !on
      report(error)
    } finally {
      delete pending[alarm.id]
    }
  }

  // -- the form ----------------------------------------------------------------

  let opening = 0 // counts opens: only the latest goes ahead

  /** Open the form for a new alarm, or with `alarm` as the speakers have it now (read again, so
   * no change made in the Sonos app meanwhile is undone), and read what it may play. */
  async function open(chosen) {
    const mine = (opening += 1)
    let alarm = null
    if (chosen) {
      await load()
      if (!mounted() || mine !== opening || failed) return // a failed read says why itself
      alarm = alarms.find((a) => a.id === chosen.id)
      if (!alarm) {
        toast.show(GONE)
        if (document.activeElement === document.body) heading.focus()
        return
      }
    }
    editing = alarm
    invalid = []
    form = alarm
      ? {
          room_uuid: alarm.room_uuid,
          start: alarm.start,
          days: [...alarm.days],
          volume: alarm.volume,
          include_linked: alarm.include_linked,
          source: sourceValue(alarm.source),
          duration: alarm.duration ?? '',
        }
      : {
          room_uuid: rooms[0]?.uuid ?? '',
          start: '07:00',
          days: [...WEEK],
          volume: 20,
          include_linked: false,
          source: 'chime',
          duration: '01:00',
        }
    readChoices()
    await tick()
    fields.start?.focus()
  }

  async function readChoices() {
    choicesFailed = ''
    const [read, saved] = await Promise.allSettled([api.getFavorites(), api.getStations()])
    if (!mounted()) return
    favorites = read.status === 'fulfilled' ? read.value : []
    stations = saved.status === 'fulfilled' ? saved.value : []
    const failure = [read, saved].find((result) => result.status === 'rejected')
    if (failure) choicesFailed = errorText(failure.reason)
  }

  /** Close the form; with `refocus`, focus goes back to what opened it. */
  async function close(refocus) {
    const opener = editing
    form = null
    editing = null
    if (!refocus) return
    await tick()
    if (mounted()) (opener ? editButtons[opener.id] : addButton)?.focus()
  }

  /** The form's choices of music of `kind` ('favorite' or 'station'): `items` as {value, label},
   * with the alarm's own first if they don't have it (not read yet, or no longer there). */
  function choices(kind, items, label) {
    const list = (items ?? []).map((item) => ({ value: `${kind}:${item.id}`, label: label(item) }))
    const own = editing?.source
    if (own?.kind === kind && !list.some((c) => c.value === sourceValue(own))) {
      list.unshift({ value: sourceValue(own), label: sourceText(own) })
    }
    return list
  }

  const favoriteChoices = $derived(choices('favorite', favorites, (f) => f.title))
  const stationChoices = $derived(choices('station', stations, (s) => s.name))
  const durations = $derived(
    editing?.duration && !DURATIONS.includes(editing.duration)
      ? [...DURATIONS, editing.duration].sort()
      : DURATIONS,
  )
  const roomKnown = $derived(!form || rooms.some((room) => room.uuid === form.room_uuid))

  function toggleDay(day) {
    const on = !form.days.includes(day)
    form.days = WEEK.filter((d) => (d === day ? on : form.days.includes(d)))
  }

  function goesOff(days) {
    const when = daysText(WEEK.filter((d) => days.includes(d)))
    if (when === 'Every day') return 'Goes off every day'
    if (when === 'Once') return 'Goes off once, the next time it comes'
    return `Goes off on ${when === 'Weekdays' || when === 'Weekends' ? when.toLowerCase() : when}`
  }

  async function save(event) {
    event.preventDefault()
    if (saving) return
    if (!form.start) {
      flag(['start'])
      return
    }
    saving = true
    const alarm = editing
    const values = form // still open when the reply comes, unless the user has moved on
    const body = {
      room_uuid: form.room_uuid,
      start: form.start,
      days: WEEK.filter((d) => form.days.includes(d)),
      enabled: alarm ? alarm.enabled : true,
      volume: Number(form.volume),
      include_linked: form.include_linked,
      source: sourceBody(form.source),
      duration: form.duration || null,
    }
    try {
      let id
      if (alarm) {
        await api.updateAlarm(alarm.id, body)
        id = alarm.id
        toast.show(`Saved the alarm at ${body.start}`)
      } else {
        id = (await api.addAlarm(body)).id
        toast.show(`Added an alarm at ${body.start}`)
      }
      if (!mounted()) return
      const shown = form === values
      if (shown) form = editing = null
      await load()
      if (shown && mounted()) (editButtons[id] ?? addButton)?.focus()
    } catch (error) {
      const shown = mounted() && form === values
      const refused = invalidFields(error).filter((key) => key in PROBLEMS)
      if (shown && refused.length) {
        flag(refused)
      } else {
        if (shown && error instanceof ApiError && error.error === 'unknown_item') {
          form = editing = null
        }
        report(error)
      }
    } finally {
      saving = false
    }
  }

  /** Mark `keys` as fields that can't be used, and focus the first. */
  async function flag(keys) {
    invalid = keys
    await tick()
    fields[keys[0]]?.focus()
  }

  function edited(key) {
    invalid = invalid.filter((k) => k !== key)
  }

  function escape(event) {
    if (event.key === 'Escape') close(true)
  }

  async function remove(alarm) {
    let deleted = true // or gone already
    try {
      await api.deleteAlarm(alarm.id)
      toast.show(`Deleted the alarm at ${alarm.start}`)
    } catch (error) {
      const gone = error instanceof ApiError && error.error === 'unknown_item'
      if (gone) toast.show(GONE) // read again below
      else report(error)
      deleted = gone
    }
    if (!mounted()) return
    if (deleted && editing?.id === alarm.id) close(false) // else what was typed stays
    await load()
    if (mounted()) heading.focus()
  }

  const problem = (key) => (invalid.includes(key) ? PROBLEMS[key] : '')
</script>

{#snippet hint(key)}
  {#if problem(key)}<p class="problem" id="alarm-{key}-problem">{problem(key)}</p>{/if}
{/snippet}

<h2 class="subheading" id="alarms-heading" tabindex="-1" bind:this={heading}>Alarms</h2>
<p class="hint">Alarms are kept on the speakers: they go off even when the hub is off.</p>

{#if failed}
  <LoadError text={failed} onretry={load} />
{:else if !alarms}
  <p class="hint">Loading…</p>
{:else if alarms.length === 0}
  {#if !unreadable}<p class="hint">No alarms yet.</p>{/if}
{:else}
  <Panel>
    <ul class="alarms" aria-labelledby="alarms-heading">
      {#each alarms as alarm (alarm.id)}
        <li class="alarm">
          <span class="alarm-text">
            <span class="time" class:off={!alarm.enabled}>{alarm.start}</span>
            <span class="meta">{roomName(alarm.room_uuid)} · {daysText(alarm.days)}</span>
            <span class="meta">
              {sourceText(alarm.source)} · Volume {alarm.volume} · {durationText(alarm.duration)}
            </span>
          </span>
          <span class="actions">
            <span class="act">
              <Toggle
                label="Alarm"
                aria-label="Alarm at {where(alarm)}"
                checked={alarm.enabled}
                disabled={!!pending[alarm.id]}
                onchange={(on) => turn(alarm, on)}
              />
            </span>
            <span class="act keys">
              <Key
                size="sm"
                label="Edit the alarm at {where(alarm)}"
                icon="edit"
                {@attach keep(editButtons, alarm.id)}
                onclick={() => open(alarm)}>Edit</Key
              >
              <span class="delete">
                <Confirm
                  label="Delete"
                  name="Delete the alarm at {where(alarm)}"
                  question="Delete the alarm at {where(alarm)}?"
                  action="Delete"
                  icon="trash"
                  onconfirm={() => remove(alarm)}
                />
              </span>
            </span>
          </span>
        </li>
      {/each}
    </ul>
  </Panel>
{/if}
{#if alarms && unreadable}
  <p class="hint">{plural(unreadable, 'alarm')} set in the Sonos app can't be shown here.</p>
{/if}

{#if form}
  <div class="form-box">
    <Panel>
      <!-- Escape anywhere in it closes it, as Cancel does. -->
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <form
        class="form"
        novalidate
        aria-labelledby="alarm-form-heading"
        onsubmit={save}
        onkeydown={escape}
      >
        <h3 class="form-heading" id="alarm-form-heading">
          {editing ? `Edit the alarm at ${editing.start}` : 'New alarm'}
        </h3>

        <div class="field">
          <label class="label" for="alarm-start">Time</label>
          <input
            class="input"
            id="alarm-start"
            type="time"
            required
            aria-invalid={invalid.includes('start')}
            aria-describedby={problem('start') ? 'alarm-start-problem' : undefined}
            bind:value={form.start}
            bind:this={fields.start}
            oninput={() => edited('start')}
          />
          {@render hint('start')}
        </div>

        <fieldset class="days" aria-describedby="alarm-days-when">
          <legend class="label">Days</legend>
          <!-- Each day a 44 px key with an LED, lit (and latched down) when the alarm goes off
               on it. -->
          <div class="week">
            {#each WEEK as day (day)}
              {@const on = form.days.includes(day)}
              <Key led="green" lit={on} pressed={on} data-day={day} onclick={() => toggleDay(day)}>
                {DAY_NAMES[day]}
              </Key>
            {/each}
          </div>
          <div class="shortcuts">
            <Key size="sm" onclick={() => (form.days = [...WEEK])}>Every day</Key>
            <Key size="sm" onclick={() => (form.days = [...WEEKDAYS])}>Weekdays</Key>
            <Key size="sm" onclick={() => (form.days = [...WEEKENDS])}>Weekends</Key>
          </div>
          <p class="hint when" id="alarm-days-when">{goesOff(form.days)}</p>
        </fieldset>

        <div class="field">
          <label class="label" for="alarm-room">Room</label>
          <select
            class="input"
            id="alarm-room"
            aria-invalid={invalid.includes('room_uuid')}
            aria-describedby={problem('room_uuid') ? 'alarm-room_uuid-problem' : undefined}
            bind:value={form.room_uuid}
            bind:this={fields.room_uuid}
            onchange={() => edited('room_uuid')}
          >
            {#each rooms as room (room.uuid)}
              <option value={room.uuid}>{room.name}</option>
            {/each}
            {#if !roomKnown}
              <option value={form.room_uuid}>{UNKNOWN_ROOM}</option>
            {/if}
          </select>
          {@render hint('room_uuid')}
        </div>

        <div class="field">
          <label class="label" for="alarm-source">Music</label>
          <select
            class="input"
            id="alarm-source"
            aria-invalid={invalid.includes('source')}
            aria-describedby={problem('source') ? 'alarm-source-problem' : undefined}
            bind:value={form.source}
            bind:this={fields.source}
            onchange={() => edited('source')}
          >
            <option value="chime">Sonos Chime</option>
            <option value="queue">The room's queue</option>
            {#if editing?.source.kind === 'other'}
              <option value="other">
                As set in the Sonos app{editing.source.title ? `: ${editing.source.title}` : ''}
              </option>
            {/if}
            {#if favoriteChoices.length}
              <optgroup label="Sonos Favorites">
                {#each favoriteChoices as choice (choice.value)}
                  <option value={choice.value}>{choice.label}</option>
                {/each}
              </optgroup>
            {/if}
            {#if stationChoices.length}
              <optgroup label="Radio stations">
                {#each stationChoices as choice (choice.value)}
                  <option value={choice.value}>{choice.label}</option>
                {/each}
              </optgroup>
            {/if}
          </select>
          {@render hint('source')}
          {#if choicesFailed}
            <LoadError text={choicesFailed} onretry={readChoices} />
          {:else if !favorites}
            <p class="hint">Reading the favorites and radio stations…</p>
          {/if}
        </div>

        <div class="field">
          <span class="top" aria-hidden="true">
            <span class="label">Volume</span>
            <span class="value">{form.volume}</span>
          </span>
          <Fader
            value={form.volume}
            min={0}
            max={100}
            label="Volume"
            oninput={(v) => (form.volume = v)}
          />
        </div>

        <div class="field">
          <label class="label" for="alarm-duration">Plays for</label>
          <select class="input" id="alarm-duration" bind:value={form.duration}>
            <option value="">Until stopped</option>
            {#each durations as duration (duration)}
              <option value={duration}>{durationText(duration)}</option>
            {/each}
          </select>
        </div>

        <div class="toggles">
          <Toggle
            label="Grouped"
            aria-label="Include grouped rooms"
            bind:checked={form.include_linked}
          />
        </div>

        <div class="buttons">
          <Key type="submit" icon={editing ? 'check' : 'add'}>{editing ? 'Save' : 'Add'}</Key>
          <Key icon="close" onclick={() => close(true)}>Cancel</Key>
        </div>
      </form>
    </Panel>
  </div>
{:else}
  <div class="add">
    <Key icon="add" {@attach keepAdd} onclick={() => open(null)}>Add alarm</Key>
  </div>
{/if}

<style>
  /* A module's name, silkscreened above it (as Settings' others). */
  .subheading {
    margin: 0 2px 6px;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.16em;
    text-transform: uppercase;
  }

  .hint {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  .alarms {
    margin: 0;
    padding: 0 10px;
    list-style: none;
  }

  /* As Settings › Rooms: the text beside the controls while it has 160 px, else above them. */
  .alarm {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    padding: 8px 0;
    border-bottom: 1px solid #000;
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  .alarm:last-child {
    border-bottom: 0;
    box-shadow: none;
  }

  .alarm-text {
    flex: 1 1 160px;
    min-width: 0;
    margin-right: 8px;
  }

  /* The time lit amber while the alarm is on, as a clock radio's. */
  .time {
    display: block;
    color: var(--amber);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 26px;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-shadow: 0 0 6px var(--amber-glow);
  }

  .time.off {
    color: var(--muted);
    text-shadow: none;
  }

  .meta {
    display: block;
    color: var(--muted);
    font-size: 0.9rem;
  }

  /* Wrapped, a line apart: each control has a top margin (.act), which the row takes back (no
     flex gap in Chrome 69). Delete's question takes what room there is. */
  .actions {
    display: flex;
    flex: 0 1 auto;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    max-width: 100%;
    margin-top: -8px;
    margin-left: auto;
  }

  .act {
    display: flex;
    margin-top: 8px;
  }

  .act.keys {
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    max-width: 100%;
    margin-left: 6px;
  }

  .delete {
    display: flex;
    flex: 0 1 auto;
    max-width: 100%;
    margin-left: 6px;
  }

  .add {
    display: flex;
    margin-top: 12px;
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
    padding: 0;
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

  .days {
    margin: 0 0 12px;
    padding: 0;
    border: none;
  }

  .week {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    grid-gap: 4px;
  }

  /* Seven to a row are under 44 px wide below 440 px: four, then three. */
  @media (max-width: 439px) {
    .week {
      grid-template-columns: repeat(4, 1fr);
    }
  }

  .shortcuts {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    grid-gap: 4px;
    margin-top: 8px;
  }

  .hint.when {
    margin: 8px 2px 0;
  }

  .top {
    display: flex;
    align-items: baseline;
  }

  .value {
    margin-left: auto;
    color: var(--amber);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 13px;
    font-weight: 600;
  }

  .toggles {
    display: flex;
    margin-bottom: 4px;
  }

  .buttons {
    display: grid;
    grid-template-columns: auto auto;
    grid-gap: 8px;
    justify-content: start;
    margin-top: 12px;
  }
</style>
