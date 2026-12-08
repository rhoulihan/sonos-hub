<script>
  // A key whose action is confirmed in the page: tapped, it becomes `question` on a panel, with
  // CANCEL and `action` (its red LED lit). Not window.confirm(): TV browsers handle native dialogs
  // poorly. Cancel (or Escape) puts focus back on the key; an Escape the question takes goes no
  // further, so a panel around it that closes on Escape stays open. After `onconfirm` focus is the
  // caller's to place, since what the key acted on is usually gone; focus() puts it back on the
  // key. `name`: the key's accessible name, if not `label`.
  import Key from '../kit/Key.svelte'
  import Panel from '../kit/Panel.svelte'

  // `icon`: the key's symbol (ICON KEYS), and its action's.
  let { label, name, question, action, icon = undefined, disabled = false, onconfirm } = $props()

  let asking = $state(false)
  let returning = false // the key takes focus when it is back
  let opener // the key's button, while it shows

  /** Focus the key (not while it asks). */
  export function focus() {
    opener?.focus()
  }

  function back() {
    returning = true
    asking = false
  }

  function confirm() {
    asking = false
    onconfirm()
  }

  function escape(event) {
    if (event.key !== 'Escape') return
    event.stopPropagation()
    back()
  }

  // Attachments: they run as the button is drawn.
  const takeFocus = (node) => node.focus()
  const keep = (node) => {
    opener = node
    if (returning) node.focus()
    returning = false
    return () => {
      if (opener === node) opener = null
    }
  }
</script>

{#if asking}
  <div class="ask" role="group" aria-label={question}>
    <Panel>
      <div class="row">
        <span class="question">{question}</span>
        <span class="choices">
          <Key icon="close" {@attach takeFocus} onclick={back} onkeydown={escape}>Cancel</Key>
          <Key led="red" lit {icon} onclick={confirm} onkeydown={escape}>{action}</Key>
        </span>
      </div>
    </Panel>
  </div>
{:else}
  <Key
    led="red"
    label={name}
    {icon}
    {disabled}
    {@attach keep}
    onclick={() => (asking = true)}>{label}</Key
  >
{/if}

<style>
  .ask {
    width: 100%;
    padding: 4px 0;
  }

  .row {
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
