<script>
  // Settings › Rooms: every room with its model and whether it is online; Rename, which renames
  // the room on the speakers themselves, so the Sonos app shows the new name too; Settings…, its
  // sound and speaker settings in a sheet (RoomSettings); and Pair… (Pairing), which makes it and
  // another room of its model one stereo pair, or Separate, which makes a pair two rooms again,
  // once confirmed. Pair… is there only for a room of one speaker that has another of its model:
  // a home theatre (a room of several speakers, no stereo pair) has neither. A room's buttons
  // share one row (.actions). A separation the hub couldn't keep from leaving both rooms one
  // name says so, and opens Rename on the right one as soon as the state has it online, unless
  // the user has moved on meanwhile: opened another sheet or panel, or moved focus anywhere.
  //
  // The rooms come from the live state: a renamed room shows its new name when the hub's state
  // does. Asking before a name another room has is in the page (not window.confirm(), which TV
  // browsers handle poorly), as Confirm.svelte does; Confirm can't ask here, since the question
  // comes from Save, and only when the name is taken.
  import { tick } from 'svelte'
  import * as api from '../lib/api.js'
  import { ApiError } from '../lib/api.js'
  import { invalidFields } from '../lib/format.js'
  import { roomsByName } from '../lib/groups.js'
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

  let editing = $state(null) // the uuid of the room being renamed
  let draft = $state('')
  let problem = $state('') // why the name can't be used
  let taken = $state(null) // the room with the name already, while asking about it
  let saving = $state(false)
  let input = $state()
  let renameButtons = $state({}) // uuid -> its Rename button
  let renamed = $state(null) // {uuid, name}: a rename the live state doesn't show yet
  let sheet = $state() // the RoomSettings sheet
  let settingsButtons = $state({}) // uuid -> its Settings… button
  let opener = null // the uuid whose Settings… opened the sheet
  let pairing = $state(null) // the uuid of the room whose Pair… is open
  let pairButtons = $state({}) // uuid -> its Pair… button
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

  // A new name can move the room's row, and a row that moves loses focus. Once the state has the
  // name, focus goes back to its Rename button, unless it has moved on to something else.
  $effect(() => {
    const room = renamed && rooms?.find((r) => r.uuid === renamed.uuid)
    if (!room || room.name !== renamed.name) return
    const button = renameButtons[room.uuid]
    if (document.activeElement === document.body) button?.focus()
    renamed = null
  })

  $effect(() => {
    const room = renameWhenShown && rooms?.find((r) => r.uuid === renameWhenShown)
    if (!room?.online) return
    renameWhenShown = null
    open(room)
  })

  let movedOnAt = 0 // counts moves on, so a separation's reply can tell one came meanwhile

  /** Focus that lands anywhere, or a tap (Safari doesn't focus a tapped button), while Rename
   * waits to open, or a separation is under way: the user has moved on (to another sheet or
   * panel, here or in another section, or the page's navigation). */
  function movedOn() {
    movedOnAt += 1
    renameWhenShown = null
  }

  async function open(room) {
    renamed = null
    pairing = null
    renameWhenShown = null
    editing = room.uuid
    draft = room.name
    problem = ''
    taken = null
    await tick()
    input?.focus()
    input?.select()
  }

  /** Close the field; with `refocus`, focus goes back to the room's Rename button. */
  async function close(uuid, refocus) {
    if (editing === uuid) editing = null
    if (!refocus) return
    await tick()
    if (mounted()) renameButtons[uuid]?.focus()
  }

  const same = (a, b) => a.toLowerCase() === b.toLowerCase()

  /** What a 422 says is wrong with the name, for the field; '' for any other error. */
  function refusal(error) {
    if (!invalidFields(error).includes('name')) return ''
    const control = (d) => d.loc?.[1] === 'name' && d.type === 'control_characters'
    return error.detail.some(control) ? CONTROL : PROBLEM
  }

  function save(event) {
    event.preventDefault()
    if (saving) return
    const room = live.state?.rooms[editing]
    if (!room) return
    const name = draft.trim()
    if (!name) {
      problem = PROBLEM
      input?.focus()
      return
    }
    if (name === room.name) {
      close(room.uuid, true)
      return
    }
    taken = rooms.find((other) => other.uuid !== room.uuid && same(other.name, name)) ?? null
    if (!taken) send(room, name)
  }

  async function send(room, name) {
    taken = null
    saving = true
    try {
      await api.renameRoom(room.uuid, name)
      toast.show(`Renamed ${room.name} to ${name}`)
      const refocus = editing === room.uuid
      if (refocus) renamed = { uuid: room.uuid, name }
      await close(room.uuid, refocus)
    } catch (error) {
      const shown = mounted() && editing === room.uuid // else there is no field to go back to
      const refused = shown && refusal(error)
      if (refused) {
        problem = refused
      } else if (error instanceof ApiError && error.status === 409) {
        toast.show(`${room.name} didn't accept that name`)
      } else if (error instanceof ApiError && error.error === 'partly_renamed') {
        toast.show(`${error.room ?? room.name} is only partly renamed: check it in the Sonos app`)
      } else {
        toast.report(error)
      }
      if (shown) {
        await tick() // Rename anyway, which had focus, has gone
        input?.focus()
      }
    } finally {
      saving = false
    }
  }

  function edited() {
    problem = ''
    taken = null
  }

  async function back() {
    taken = null
    await tick()
    input?.focus()
  }

  function escape(event) {
    if (event.key !== 'Escape') return
    if (taken) back()
    else close(editing, true)
  }

  const focus = (node) => node.focus() // an attachment: it runs as the element is drawn

  async function openPairing(room) {
    editing = null
    taken = null
    renameWhenShown = null
    pairing = room.uuid
    await tick()
    pairingPanel?.focus()
  }

  /** Close Pair… on room `uuid`: focus goes back to its Pair… button. */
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
   * two rooms are left with one name, to Rename on the right one, open. */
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
    sheet.open(room)
  }

  /** The sheet has closed: focus goes back to the button that opened it, if it is still there. */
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
  <ul class="rooms" aria-label="Rooms">
    {#each rooms as room (room.uuid)}
      <li class="room">
        {#if editing === room.uuid}
          <form class="rename" novalidate onsubmit={save}>
            <label class="label" for="room-name">New name for {room.name}</label>
            <input
              class="input"
              id="room-name"
              type="text"
              maxlength={MAX}
              autocomplete="off"
              aria-invalid={!!problem}
              aria-describedby={problem ? 'room-name-problem' : undefined}
              bind:value={draft}
              bind:this={input}
              oninput={edited}
              onkeydown={escape}
            />
            {#if problem}<p class="problem" id="room-name-problem">{problem}</p>{/if}
            {#if taken}
              {@const question = `${taken.name} already exists — rename anyway?`}
              <div class="ask" role="group" aria-label={question}>
                <span class="question">{question}</span>
                <span class="choices">
                  <button
                    class="choice"
                    type="button"
                    {@attach focus}
                    onclick={back}
                    onkeydown={escape}
                  >
                    Cancel
                  </button>
                  <button
                    class="choice warn"
                    type="button"
                    onclick={() => send(room, draft.trim())}
                    onkeydown={escape}
                  >
                    Rename anyway
                  </button>
                </span>
              </div>
            {:else}
              <div class="buttons">
                <button class="primary" type="submit" aria-disabled={saving}>Save</button>
                <button
                  class="secondary cancel"
                  type="button"
                  onclick={() => close(room.uuid, true)}
                >
                  Cancel
                </button>
              </div>
            {/if}
          </form>
        {:else if pairing === room.uuid}
          <Pairing
            bind:this={pairingPanel}
            {room}
            {live}
            onclose={() => closePairing(room.uuid)}
            onpaired={paired}
          />
        {:else}
          <span class="room-text">
            <span class="room-name">{room.name}</span>
            <span class="meta">{meta(room)}</span>
            {#if !room.online}
              <span class="reason" id="offline-{room.uuid}">Change it once it is back online</span>
            {/if}
          </span>
          <span class="actions">
            <button
              class="secondary act"
              type="button"
              aria-label="Rename {room.name}"
              aria-describedby={room.online ? undefined : `offline-${room.uuid}`}
              disabled={!room.online}
              bind:this={renameButtons[room.uuid]}
              onclick={() => open(room)}
            >
              Rename
            </button>
            <button
              class="secondary settings act"
              type="button"
              aria-label="Settings for {room.name}"
              aria-describedby={room.online ? undefined : `offline-${room.uuid}`}
              disabled={!room.online}
              bind:this={settingsButtons[room.uuid]}
              onclick={() => openSettings(room)}
            >
              Settings…
            </button>
            {#if room.stereo_pair}
              <span class="separate act">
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
              <button
                class="secondary pair act"
                type="button"
                aria-label="Pair {room.name}"
                aria-describedby={room.online ? undefined : `offline-${room.uuid}`}
                disabled={!room.online}
                bind:this={pairButtons[room.uuid]}
                onclick={() => openPairing(room)}
              >
                Pair…
              </button>
            {/if}
          </span>
        {/if}
      </li>
    {/each}
  </ul>
{/if}

<RoomSettings bind:this={sheet} rooms={rooms ?? []} onclose={settingsClosed} />

<style>
  .hint {
    margin: 8px 0;
    color: var(--muted);
  }

  .rooms {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .room {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
  }

  /* Beside the buttons while it has 160 px; on a phone, the buttons go on a line of their own. */
  .room-text {
    flex: 1 1 160px;
    min-width: 0;
    margin-right: 8px;
  }

  .room-name {
    display: block;
    font-weight: 600;
  }

  .meta {
    display: block;
    color: var(--muted);
    font-size: 0.9rem;
  }

  .reason {
    display: block;
    color: var(--muted);
    font-size: 0.9rem;
  }

  /* Its buttons wrap when the row is narrow, a line apart: each has a top margin (.act), which
     the row's own takes back (no flex gap in Chrome 69). Separate's question takes what room
     there is. */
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
    margin-top: 8px;
  }

  .separate {
    display: flex;
    flex: 0 1 auto;
    max-width: 100%;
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

  .secondary:disabled {
    opacity: 0.4;
    cursor: default;
  }

  /* So a room's three buttons fit one line on a 320 px phone. */
  @media (max-width: 359px) {
    .primary,
    .secondary {
      padding: 0 12px;
    }
  }

  .rename {
    width: 100%;
    max-width: 480px;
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
    margin-top: 12px;
  }

  .secondary.cancel,
  .secondary.settings,
  .secondary.pair,
  .separate {
    margin-left: 8px;
  }

  .ask {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 12px;
  }

  .question {
    flex: 1 1 auto;
    margin: 4px 12px 4px 0;
    font-weight: 500;
  }

  .choices {
    flex: none;
    margin: 4px 0;
  }

  .choice {
    min-width: 44px;
    min-height: 44px;
    padding: 0 16px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: transparent;
    color: var(--text);
    font-weight: 500;
    cursor: pointer;
  }

  .choice.warn {
    margin-left: 8px;
    border-color: var(--danger);
    background: var(--danger);
    color: var(--danger-text);
  }
</style>
