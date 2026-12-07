<script>
  // A button whose action is confirmed in the page: tapped, it becomes `question` with Cancel and
  // `action`. Not window.confirm(): TV browsers handle native dialogs poorly. Cancel (or Escape)
  // puts focus back on the button; after `onconfirm` focus is the caller's to place, since what
  // the button acted on is usually gone. `name`: the button's accessible name, if not `label`.
  let { label, name, question, action, disabled = false, onconfirm } = $props()

  let asking = $state(false)
  let returning = false // the button takes focus when it is back

  function back() {
    returning = true
    asking = false
  }

  function confirm() {
    asking = false
    onconfirm()
  }

  function escape(event) {
    if (event.key === 'Escape') back()
  }

  // Attachments: they run as the element is drawn.
  const focus = (node) => node.focus()
  const refocus = (node) => {
    if (returning) node.focus()
    returning = false
  }
</script>

{#if asking}
  <div class="ask" role="group" aria-label={question}>
    <span class="question">{question}</span>
    <span class="choices">
      <button class="choice" type="button" {@attach focus} onclick={back} onkeydown={escape}>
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
