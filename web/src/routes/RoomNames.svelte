<script>
  // Settings › Rooms: every room with its model and whether it is online; Rename, which renames
  // the room on the speakers themselves, so the Sonos app shows the new name too; and Settings…,
  // its sound and speaker settings in a sheet (RoomSettings). A room's buttons share one row
  // (.actions), the place for more of them (pairing).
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

  // A new name can move the room's row, and a row that moves loses focus. Once the state has the
  // name, focus goes back to its Rename button, unless it has moved on to something else.
  $effect(() => {
    const room = renamed && rooms?.find((r) => r.uuid === renamed.uuid)
    if (!room || room.name !== renamed.name) return
    const button = renameButtons[room.uuid]
    if (document.activeElement === document.body) button?.focus()
    renamed = null
  })

  async function open(room) {
    renamed = null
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

  function openSettings(room) {
    opener = room.uuid
    sheet.open(room)
  }

  /** The sheet has closed: focus goes back to the button that opened it, if it is still there. */
  function settingsClosed() {
    const button = mounted() && settingsButtons[opener]
    if (button && !button.disabled) button.focus()
  }
</script>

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
        {:else}
          <span class="room-text">
            <span class="room-name">{room.name}</span>
            <span class="meta">{room.model} · {room.online ? 'Online' : 'Offline'}</span>
            {#if !room.online}
              <span class="reason" id="offline-{room.uuid}">
                Rename it or change its settings once it is back online
              </span>
            {/if}
          </span>
          <span class="actions">
            <button
              class="secondary"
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
              class="secondary settings"
              type="button"
              aria-label="Settings for {room.name}"
              aria-describedby={room.online ? undefined : `offline-${room.uuid}`}
              disabled={!room.online}
              bind:this={settingsButtons[room.uuid]}
              onclick={() => openSettings(room)}
            >
              Settings…
            </button>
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

  .room-text {
    flex: 1 1 0;
    min-width: 0;
    margin-right: 8px;
  }

  .room-name {
    display: block;
    font-weight: 600;
  }

  /* It wraps, not cut short: beside a room's two buttons a phone has room for little. */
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

  .actions {
    flex: none;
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
  .secondary.settings {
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
