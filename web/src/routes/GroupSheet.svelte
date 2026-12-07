<script>
  // "Group…": every room with a checkbox, checked when it plays in this group. Checking a room
  // joins it to the group, unchecking takes it out; the hub's state then redraws the cards.
  //
  // Each box is controlled: it shows what was asked while that request is pending (the row is
  // disabled meanwhile), else whether the state has the room in `members`. Requests go one at a
  // time, in the order they were made, so a later tap never lands before an earlier one.
  import { join, unjoin } from '../lib/api.js'
  import { errorText } from '../lib/format.js'

  let { coord, name, members, rooms } = $props()

  let dialog
  let error = $state('')
  let pending = $state({}) // uuid -> the checked value asked for, until its request settles
  let queue = Promise.resolve()

  export function open() {
    error = ''
    dialog.showModal()
  }

  function checked(uuid) {
    return uuid in pending ? pending[uuid] : members.includes(uuid)
  }

  function toggle(room, event) {
    const want = event.currentTarget.checked
    pending[room.uuid] = want
    error = ''
    queue = queue.then(async () => {
      try {
        if (want) await join(room.uuid, coord)
        else await unjoin(room.uuid)
      } catch (e) {
        error = errorText(e) // shown here: a toast would be under the sheet
      } finally {
        delete pending[room.uuid] // the box shows the state again
      }
    })
  }

  function closeOnBackdrop(event) {
    if (event.target === dialog) dialog.close() // the sheet fills the dialog: this is outside it
  }
</script>

<!-- Escape and Done close it too; this is for a tap beside the sheet. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog class="sheet" bind:this={dialog} aria-labelledby="sheet-{coord}" onclick={closeOnBackdrop}>
  <div class="body">
    <h2 class="title" id="sheet-{coord}">Group with {name}</h2>
    <p class="hint">Checked rooms play together.</p>
    <ul class="list">
      {#each rooms as room (room.uuid)}
        <li class="item">
          <label class="row" class:offline={!room.online}>
            <input
              class="box"
              type="checkbox"
              checked={checked(room.uuid)}
              disabled={room.uuid in pending ||
                !room.online ||
                (room.uuid === coord && members.length === 1)}
              onchange={(event) => toggle(room, event)}
            />
            <span class="name">{room.name}</span>
            {#if !room.online}<span class="tag">Offline</span>{/if}
          </label>
        </li>
      {/each}
    </ul>
    <p class="error" role="alert">{error}</p>
    <button class="done" type="button" onclick={() => dialog.close()}>Done</button>
  </div>
</dialog>

<style>
  /* A bottom sheet on a phone, a centred box from 700 px. */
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
    margin: 0;
    font-size: 1.2rem;
  }

  .hint {
    margin: 4px 0 8px;
    color: var(--muted);
  }

  .list {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .item {
    border-bottom: 1px solid var(--border);
  }

  .row {
    display: flex;
    align-items: center;
    min-height: 52px;
    cursor: pointer;
  }

  .row.offline {
    color: var(--muted);
    cursor: default;
  }

  .box {
    flex: none;
    width: 22px;
    height: 22px;
    margin: 0 12px 0 0;
  }

  .name {
    flex: 1;
  }

  .tag {
    flex: none;
    padding: 2px 8px;
    border-radius: 999px;
    background: var(--border);
    color: var(--muted);
    font-size: 0.8rem;
    font-weight: 600;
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
