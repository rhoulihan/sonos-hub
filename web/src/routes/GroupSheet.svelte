<script>
  // "Group…": every room as a key, pressed with its LED lit when it plays in this group. Pressing
  // a room joins it to the group, releasing it takes it out; the hub's state then redraws the
  // strips. Each room in the group also has a mini fader for its own volume, and MUTE.
  //
  // Each room key is controlled: it shows what was asked while that request is pending (the key
  // is disabled meanwhile), else whether the state has the room in `members`. Requests go one at a
  // time, in the order they were made, so a later tap never lands before an earlier one. MUTE
  // shows what a tap asked for at once, while its request is in flight; once the last one for that
  // room settles, the hub's state wins.
  //
  // The sheet is modal, which makes the display under it inert: its errors show here, in its own
  // alert line, never on the display. So does any error the app reports while it is open (a
  // request sent before it opened that fails later); the display keeps that one too. A new tap
  // clears it, and so does a fader move as it starts (not each value it sends: one that failed
  // mid-move stays said).
  // Opening it puts its group on the display (the display shows the group sheet's group).
  import { untrack } from 'svelte'
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'
  import Rack from '../kit/Rack.svelte'
  import { join, setMute, setRoomVolume, unjoin } from '../lib/api.js'
  import { focus } from '../lib/focus.svelte.js'
  import { errorText } from '../lib/format.js'
  import { toast } from '../lib/toast.svelte.js'
  import VolumeSlider from './VolumeSlider.svelte'

  let { coord, name, members, rooms } = $props()

  let dialog
  let showing = false // open: not state, so opening doesn't count an error already shown as new
  let error = $state('')
  let pending = $state({}) // uuid -> the in-group value asked for, until its request settles
  let queue = Promise.resolve()
  let muting = $state({}) // uuid -> the mute asked for, while its request is in flight
  const muteRequests = {} // uuid -> the latest mute request

  export function open() {
    error = ''
    showing = true
    focus.touch(coord)
    dialog.showModal()
  }

  // A new error the app reports while the sheet is open.
  $effect(() => {
    const message = toast.message
    if (message?.kind === 'error' && showing) untrack(() => (error = message.text))
  })

  const inGroup = (uuid) => (uuid in pending ? pending[uuid] : members.includes(uuid))
  const muted = (room) => muting[room.uuid] ?? room.muted
  const report = (e) => (error = errorText(e))

  function toggle(room) {
    const want = !inGroup(room.uuid)
    pending[room.uuid] = want
    error = ''
    queue = queue.then(async () => {
      try {
        if (want) await join(room.uuid, coord)
        else await unjoin(room.uuid)
      } catch (e) {
        report(e)
      } finally {
        delete pending[room.uuid] // the key shows the state again
      }
    })
  }

  function toggleMute(room) {
    const mute = !muted(room)
    const request = setMute(room.uuid, mute)
    error = ''
    muting[room.uuid] = mute
    muteRequests[room.uuid] = request
    request.catch(report).finally(() => {
      if (muteRequests[room.uuid] !== request) return // a later tap's request is still in flight
      delete muteRequests[room.uuid]
      delete muting[room.uuid]
    })
  }

  function closeOnBackdrop(event) {
    if (event.target === dialog) dialog.close() // the sheet fills the dialog: this is outside it
  }
</script>

<!-- Escape and Done close it too; this is for a tap beside the sheet. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
  class="sheet"
  bind:this={dialog}
  aria-labelledby="sheet-{coord}"
  onclick={closeOnBackdrop}
  onclose={() => (showing = false)}
>
  <Rack label="Group">
    <h2 class="title" id="sheet-{coord}">Group with {name}</h2>
    <p class="hint">Lit rooms play together.</p>
    <Panel>
      <ul class="list">
        {#each rooms as room (room.uuid)}
          {@const member = members.includes(room.uuid)}
          <li class="room" class:offline={!room.online}>
            <div class="line">
              <Key
                led="green"
                lit={inGroup(room.uuid)}
                pressed={inGroup(room.uuid)}
                disabled={room.uuid in pending ||
                  !room.online ||
                  (room.uuid === coord && members.length === 1)}
                onclick={() => toggle(room)}>{room.name}</Key
              >
              {#if !room.online}<span class="tag">Offline</span>{/if}
              {#if member}
                <span class="mute">
                  <Key
                    size="sm"
                    led="red"
                    lit={muted(room)}
                    pressed={muted(room)}
                    label="Mute {room.name}"
                    icon="mute"
                    disabled={!room.online}
                    onclick={() => toggleMute(room)}>Mute</Key
                  >
                </span>
              {/if}
            </div>
            {#if member}
              <VolumeSlider
                value={room.volume}
                label="{room.name} volume"
                ladder={false}
                disabled={!room.online}
                onstart={() => (error = '')}
                onvolume={(volume) => setRoomVolume(room.uuid, volume)}
                onerror={report}
              />
            {/if}
          </li>
        {/each}
      </ul>
    </Panel>
    <p class="error" role="alert">{error}</p>
    <div class="done"><Key icon="check" onclick={() => dialog.close()}>Done</Key></div>
  </Rack>
</dialog>

<style>
  /* A bottom sheet on a phone, a centred box from 700 px: a rack unit of its own. */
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

  .title {
    margin: 4px 2px 0;
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }

  .hint {
    margin: 2px 2px 10px;
    color: var(--muted);
  }

  .list {
    margin: 0;
    padding: 4px 10px;
    list-style: none;
  }

  .room {
    padding: 8px 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
  }

  .room:last-child {
    border-bottom: 0;
  }

  .room.offline {
    color: var(--muted);
  }

  /* The room's key takes the width; its tag, and MUTE in a column of its own, at the right. */
  .line {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto 64px;
    grid-gap: 8px;
    align-items: center;
  }

  .tag {
    grid-column: 2;
    padding: 2px 8px;
    border-radius: 2px;
    background: var(--panel-1);
    color: var(--muted);
    font-family: 'Barlow Condensed', 'Arial Narrow', sans-serif;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.12em;
    text-transform: uppercase;
  }

  /* Its own column, so every room's key is as wide; the key fills it. */
  .mute {
    display: grid;
    grid-column: 3;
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
