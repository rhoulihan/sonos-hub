<script>
  // A button whose action is confirmed in the page: tapped, it becomes `question` with Cancel and
  // `action`. Not window.confirm(): TV browsers handle native dialogs poorly. Cancel (or Escape)
  // puts focus back on the button; an Escape the question takes goes no further, so a panel
  // around it that closes on Escape stays open. After `onconfirm` focus is the caller's to place,
  // since what the button acted on is usually gone; focus() puts it back on the button.
  // `name`: the button's accessible name, if not `label`.
  let { label, name, question, action, disabled = false, onconfirm } = $props()

  let asking = $state(false)
  let returning = false // the button takes focus when it is back
  let opener = $state()

  /** Focus the button (not while it asks). */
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

  // Attachments: they run as the element is drawn.
  const takeFocus = (node) => node.focus()
  const refocus = (node) => {
    if (returning) node.focus()
    returning = false
  }
</script>

{#if asking}
  <div class="ask" role="group" aria-label={question}>
    <span class="question">{question}</span>
    <span class="choices">
      <button class="choice" type="button" {@attach takeFocus} onclick={back} onkeydown={escape}>
        Cancel
      </button>
      <button class="choice danger" type="button" onclick={confirm} onkeydown={escape}>
        {action}
      </button>
    </span>
  </div>
{:else}
  <button
    class="opener"
    type="button"
    aria-label={name}
    {disabled}
    bind:this={opener}
    {@attach refocus}
    onclick={() => (asking = true)}
  >
    {label}
  </button>
{/if}

<style>
  .opener,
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

  .opener {
    color: var(--danger);
  }

  .opener:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .ask {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    width: 100%;
    padding: 8px 0;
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

  .choice.danger {
    margin-left: 8px;
    border-color: var(--danger);
    background: var(--danger);
    color: var(--danger-text);
  }
</style>
