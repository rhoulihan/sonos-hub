<script>
  // Settings › Rooms: every room, its name on tape, with its model and whether it is online;
  // RENAME, which renames the room on the speakers themselves, so the Sonos app shows the new
  // name too; SETTINGS…, its channel setup in a sheet (RoomSettings); and PAIR… (Pairing), which
  // makes it and another room of its model one stereo pair, or SEPARATE, which makes a pair two
  // rooms again, once confirmed. PAIR… is there only for a room of one speaker that has another
  // of its model: a home theatre (a room of several speakers, no stereo pair) has neither. A
  // room's keys share one row (.actions). A separation the hub couldn't keep from leaving both
  // rooms one name says so, and opens RENAME on the right one as soon as the state has it online,
  // unless the user has moved on meanwhile: opened another sheet or panel, or moved focus anywhere.
  //
  // The new name is typed into the display: a RENAME <ROOM> form (lib/display.svelte.js) with
  // the name in it, selected. While a save is under way the form shows it busy (SAVE off, the
  // title line "RENAME PATIO…"). SAVE checks it, and a name another room has is asked about in the
  // page, in the room's row (not window.confirm(), which TV browsers handle poorly; Confirm can't
  // ask here, since the question comes from SAVE, and only when the name is taken): CANCEL puts
  // focus back in the form, RENAME ANYWAY sends it. A save that fails (the room has gone offline,
  // a name the hub refuses) is said with display.refuse: in the form's title line, while the
  // form stays open with the name typed. The form closes once the room is renamed, on CANCEL, or
  // when the page goes; another form opened in its place (a Spotify paste) ends the rename. A
  // message of its own still showing goes with it.
  //
  // The rooms come from the live state: a renamed room shows its new name when the hub's state
  // does.
  import { onDestroy, tick, untrack } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import TapeLabel from '../kit/TapeLabel.svelte'
  import * as api from '../lib/api.js'
  import { ApiError } from '../lib/api.js'
  import { display } from '../lib/display.svelte.js'
  import { errorText, invalidFields } from '../lib/format.js'
  import { groupCards, roomsByName } from '../lib/groups.js'
  import { trackMounted } from '../lib/mounted.js'
  import { toast } from '../lib/toast.svelte.js'
  import Confirm from './Confirm.svelte'
  import Pairing from './Pairing.svelte'
  import RoomSettings from './RoomSettings.svelte'

  let { live } = $props()

  // A reply that ends after the page has gone is only reported: nothing is read or focused.
  const mounted = trackMounted()

  const MAX = 30 // characters in a name, as the hub allows
  const PROBLEM = `Enter a name of 1 to ${MAX} characters`
  const CONTROL = "Names can't contain tabs or other control characters"

  const rooms = $derived(live.state ? roomsByName(live.state) : null)

  let editing = $state(null) // the uuid of the room being renamed: its form is open
  let draft = '' // the name typed in the form
  let taken = $state(null) // the room with the name already, while asking about it
  let saving = false
  let renameForm = $state.raw(null) // the RENAME form opened for `editing`
  let closeForm = null // closes it
  let problem = '' // the message the form's last refused save said
  const renameButtons = {} // uuid -> its Rename key
  let renamed = $state(null) // {uuid, name}: a rename the live state doesn't show yet
  let sheet = $state() // the RoomSettings sheet
  const settingsButtons = {} // uuid -> its Settings… key
  let opener = null // the uuid whose Settings… opened the sheet
  let pairing = $state(null) // the uuid of the room whose Pair… is open
  const pairButtons = {} // uuid -> its Pair… key
  let pairingPanel = $state()
  let separating = $state(null) // the uuid of the pair being separated
  let separateButtons = $state({}) // uuid -> its Separate (a Confirm)
  let renameWhenShown = $state(null) // a room's uuid: open Rename on it once the state has it

  /** A room of one speaker: it can be one half of a stereo pair. */
  const single = (room) => room.member_uuids.length === 1 && !room.stereo_pair
  /** Whether `room` can pair at all: it and another room of its model are one speaker each. */
  const pairable = (room) =>
    single(room) &&
    !!room.model &&
    rooms.some((other) => other.uuid !== room.uuid && other.model === room.model && single(other))
  /** A room's model, whether it is a stereo pair, and whether it is online. */
  const meta = (room) =>
    [room.model, room.stereo_pair && 'Stereo pair', room.online ? 'Online' : 'Offline']
      .filter(Boolean)
      .join(' · ')
  /** The strip on Rooms the room is on (CH <n>): its group's place there. */
  function channelOf(uuid) {
    const at = groupCards(live.state).findIndex((card) => card.rooms.some((r) => r.uuid === uuid))
    return at < 0 ? null : at + 1
  }

  /** An attachment: `node` is buttons[uuid] while it is drawn. */
  const keep = (buttons, uuid) => (node) => {
    buttons[uuid] = node
    return () => {
      if (buttons[uuid] === node) delete buttons[uuid]
    }
  }

  // A new name can move the room's row, and a row that moves loses focus. Once the state has the
  // name, focus goes back to its Rename key, unless it has moved on to something else.
  $effect(() => {
    const room = renamed && rooms?.find((r) => r.uuid === renamed.uuid)
    if (!room || room.name !== renamed.name) return
    if (document.activeElement === document.body) renameButtons[room.uuid]?.focus()
    renamed = null
  })

  $effect(() => {
    const room = renameWhenShown && rooms?.find((r) => r.uuid === renameWhenShown)
    if (!room?.online) return
    renameWhenShown = null
    untrack(() => open(room))
  })

  // The form gone some other way (another form opened in its place): the rename stops with it.
  $effect(() => {
    if (editing && display.form !== renameForm) untrack(stop)
  })

  // Its refusal cleared while its form is still open (typed in, or its message dismissed by a
  // tap on the dots): that message is no longer its own to dismiss.
  $effect(() => {
    if (renameForm && display.form === renameForm && !display.refusal) untrack(() => (problem = ''))
  })

  onDestroy(() => stop())

  let movedOnAt = 0 // counts moves on, so a separation's reply can tell one came meanwhile

  /** Focus that lands anywhere, or a tap (Safari doesn't focus a tapped button), while Rename
   * waits to open, or a separation is under way: the user has moved on (to another sheet or
   * panel, here or in another section, or the page's navigation). */
  function movedOn() {
    movedOnAt += 1
    renameWhenShown = null
  }

  /** RENAME on `room`: its form in the display, with its name. */
  function open(room) {
    renamed = null
    pairing = null
    renameWhenShown = null
    stop()
    editing = room.uuid
    draft = room.name
    closeForm = display.openForm({
      title: `RENAME ${room.name.toUpperCase()}`,
      value: room.name,
      maxLength: MAX,
      onInput: edited,
      onSave: save,
      onCancel: cancelled,
    })
    renameForm = display.form
  }

  /**
   * End the rename: its form closes (if it is still open), the question goes, and so does the
   * message of its refused save if that still shows.
   */
  function stop() {
    const close = closeForm
    editing = null
    taken = null
    closeForm = null
    renameForm = null
    close?.()
    if (problem && toast.kind === 'error' && toast.text === problem) toast.dismiss()
    problem = ''
  }

  /** The form has closed (CANCEL, Escape, or renamed): focus left on nothing goes back to the
   * room's Rename key (the display gives it back to what opened the form, if it can). */
  async function refocus(uuid) {
    await tick()
    const lost = !document.activeElement || document.activeElement === document.body
    if (mounted() && lost) renameButtons[uuid]?.focus()
  }

  function cancelled() {
    const uuid = editing
    stop()
    refocus(uuid)
  }

  const same = (a, b) => a.toLowerCase() === b.toLowerCase()

  /** What a 422 says is wrong with the name; '' for any other error. */
  function refusal(error) {
    if (!invalidFields(error).includes('name')) return ''
    const control = (d) => d.loc?.[1] === 'name' && d.type === 'control_characters'
    return error.detail.some(control) ? CONTROL : PROBLEM
  }

  /** Say why the save was refused, in the form's title line: a failed request, or a text. */
  function refuse(reason) {
    problem = typeof reason === 'string' ? reason : errorText(reason)
    display.refuse(reason)
  }

  /** SAVE (or Enter) in the form. */
  function save(text) {
    if (saving) return
    const room = live.state?.rooms[editing]
    if (!room) {
      stop() // gone (paired into another room): nothing to rename
      return
    }
    const name = text.trim()
    if (!name) {
      refuse(PROBLEM)
      return
    }
    if (name === room.name) {
      const uuid = room.uuid
      stop()
      refocus(uuid)
      return
    }
    taken = rooms.find((other) => other.uuid !== room.uuid && same(other.name, name)) ?? null
    if (taken) ask()
    else send(room, name)
  }

  /** The question about a name another room has takes focus: as it shows, and on each SAVE of
   * that name again (the same question, still showing). */
  async function ask() {
    await tick()
    if (mounted()) askCancel?.focus()
  }

  async function send(room, name) {
    taken = null
    saving = true
    const form = renameForm
    const open = () => mounted() && form !== null && display.form === form
    display.setBusy(form, true) // SAVE off, the title line "RENAME PATIO…", until it settles
    try {
      await api.renameRoom(room.uuid, name)
      toast.show(`Renamed ${room.name} to ${name}`)
      if (open()) {
        renamed = { uuid: room.uuid, name }
        stop()
        refocus(room.uuid)
      }
    } catch (error) {
      let reason = refusal(error)
      if (!reason && error instanceof ApiError && error.status === 409) {
        reason = `${room.name} didn't accept that name`
      } else if (!reason && error instanceof ApiError && error.error === 'partly_renamed') {
        reason = `${error.room ?? room.name} is only partly renamed: check it in the Sonos app`
      }
      // The form is still open on this room: it says why, and keeps the name typed.
      if (open()) refuse(reason || error)
      else if (reason && !(error instanceof ApiError && error.status === 422)) toast.show(reason)
      else toast.report(error)
    } finally {
      saving = false
      display.setBusy(form, false)
    }
  }

  /** A keystroke in the form: a question about the last name goes. */
  function edited(text) {
    draft = text
    taken = null
    problem = ''
  }

  /** CANCEL on the question: back to the form. */
  function back() {
    taken = null
    display.focusForm()
  }

  function escape(event) {
    if (event.key === 'Escape') back()
  }

  let askCancel = null // the question's Cancel, while it is drawn
  /** An attachment: the question's Cancel takes focus as it is drawn, and is kept. */
  const keepAsk = (node) => {
    askCancel = node
    node.focus()
    return () => {
      if (askCancel === node) askCancel = null
    }
  }

  async function openPairing(room) {
    stop()
    renameWhenShown = null
    pairing = room.uuid
    await tick()
    pairingPanel?.focus()
  }

  /** Close Pair… on room `uuid`: focus goes back to its Pair… key. */
  async function closePairing(uuid) {
    if (pairing === uuid) pairing = null
    await tick()
    if (mounted()) pairButtons[uuid]?.focus()
  }

  /** The pair is made: it is room `left`, whose Rename takes focus (Pair… is gone). */
  async function paired(left) {
    pairing = null
    await tick()
    if (mounted()) renameButtons[left]?.focus()
  }

  /** Separate pair `room`. Focus goes to its Rename, or back to Separate if that failed; if the
   * two rooms are left with one name, the right one's form opens (RENAME). */
  async function separate(room) {
    separating = room.uuid
    const seen = movedOnAt
    let reply = null
    try {
      reply = await api.separatePair(room.uuid)
      if (reply?.same_name) toast.show(`Both speakers are called ${reply.name} — rename one`)
      else toast.show(`${room.name} is two rooms again`)
    } catch (error) {
      toast.report(error)
    } finally {
      separating = null
    }
    await tick()
    if (!mounted()) return
    if (!reply) separateButtons[room.uuid]?.focus()
    else if (reply.same_name && reply.room && movedOnAt === seen) renameWhenShown = reply.room
    else renameButtons[room.uuid]?.focus()
  }

  function openSettings(room) {
    renameWhenShown = null
    opener = room.uuid
    sheet.open({ ...room, channel: channelOf(room.uuid) })
  }

  /** The sheet has closed: focus goes back to the key that opened it, if it is still there. */
  function settingsClosed() {
    const button = mounted() && settingsButtons[opener]
    if (button && !button.disabled) button.focus()
  }
</script>

<svelte:document onfocusin={movedOn} onpointerdown={movedOn} />

{#if !rooms}
  <p class="hint">Loading…</p>
{:else if rooms.length === 0}
  <p class="hint">No rooms yet. Run Discover to find the speakers.</p>
{:else}
  <Panel>
    <ul class="rooms" aria-label="Rooms">
      {#each rooms as room (room.uuid)}
        {@const offline = room.online ? undefined : `offline-${room.uuid}`}
        <li class="room">
          {#if pairing === room.uuid}
            <Pairing
              bind:this={pairingPanel}
              {room}
              {live}
              onclose={() => closePairing(room.uuid)}
              onpaired={paired}
            />
          {:else}
            <span class="room-text">
              <span class="room-name"><TapeLabel text={room.name} /></span>
              <span class="meta">{meta(room)}</span>
              {#if !room.online}
                <span class="reason" id={offline}>Change it once it is back online</span>
              {/if}
            </span>
            <span class="actions">
              <span class="act">
                <Key
                  size="sm"
                  label="Rename {room.name}"
                  aria-describedby={offline}
                  disabled={!room.online}
                  {@attach keep(renameButtons, room.uuid)}
                  onclick={() => open(room)}>Rename</Key
                >
              </span>
              <span class="act">
                <Key
                  size="sm"
                  label="Settings for {room.name}"
                  aria-describedby={offline}
                  disabled={!room.online}
                  {@attach keep(settingsButtons, room.uuid)}
                  onclick={() => openSettings(room)}>Settings…</Key
                >
              </span>
              {#if room.stereo_pair}
                <span class="act separate">
                  <Confirm
                    bind:this={separateButtons[room.uuid]}
                    label="Separate"
                    name="Separate {room.name}"
                    question="Separate {room.name} into two rooms?"
                    action="Separate"
                    disabled={!room.online || separating === room.uuid}
                    onconfirm={() => separate(room)}
                  />
                </span>
              {:else if pairable(room)}
                <span class="act">
                  <Key
                    size="sm"
                    label="Pair {room.name}"
                    aria-describedby={offline}
                    disabled={!room.online}
                    {@attach keep(pairButtons, room.uuid)}
                    onclick={() => openPairing(room)}>Pair…</Key
                  >
                </span>
              {/if}
            </span>
            {#if taken && editing === room.uuid}
              {@const question = `${taken.name} already exists — rename anyway?`}
              <div class="ask" role="group" aria-label={question}>
                <Panel>
                  <div class="ask-row">
                    <span class="question">{question}</span>
                    <span class="choices">
                      <Key {@attach keepAsk} onclick={back} onkeydown={escape}>Cancel</Key>
                      <Key
                        led="red"
                        lit
                        onclick={() => send(room, draft.trim())}
                        onkeydown={escape}>Rename anyway</Key
                      >
                    </span>
                  </div>
                </Panel>
              </div>
            {/if}
          {/if}
        </li>
      {/each}
    </ul>
  </Panel>
{/if}

<RoomSettings bind:this={sheet} rooms={rooms ?? []} onclose={settingsClosed} />

<style>
  .hint {
    margin: 0 2px 8px;
    color: var(--muted);
  }

  .rooms {
    margin: 0;
    padding: 0 10px;
    list-style: none;
  }

  /* The text beside the keys while it has 160 px; on a narrow phone, the keys go on a line of
     their own. */
  .room {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    padding: 8px 0;
    border-bottom: 1px solid #000;
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.05);
  }

  .room:last-child {
    border-bottom: 0;
    box-shadow: none;
  }

  .room-text {
    flex: 1 1 160px;
    min-width: 0;
    margin-right: 8px;
  }

  .room-name {
    display: block;
    margin-bottom: 2px;
  }

  .meta,
  .reason {
    display: block;
    color: var(--muted);
    font-size: 0.9rem;
  }

  /* Its keys wrap when the row is narrow, a line apart: each has a top margin (.act), which the
     row's own takes back (no flex gap in Chrome 69). Separate's question takes what room there
     is. */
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
    margin-left: 6px;
  }

  .separate {
    flex: 0 1 auto;
    max-width: 100%;
  }

  .ask {
    width: 100%;
    margin-top: 8px;
  }

  .ask-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    padding: 4px 8px;
  }

  .question {
    flex: 1 1 auto;
    margin: 4px 12px 4px 0;
    font-weight: 500;
  }

  .choices {
    display: grid;
    grid-template-columns: auto auto;
    grid-gap: 8px;
    flex: none;
    margin: 4px 0;
  }
</style>
