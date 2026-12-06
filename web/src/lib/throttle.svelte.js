/**
 * Send the latest of a stream of values, such as a slider's while it is dragged, without flooding
 * the hub: one send at a time, at most one every `ms`, and the last value pushed is always sent.
 * A value pushed while a send is in flight, or less than `ms` after it started, waits; a newer
 * one replaces it. One send at a time also keeps the values in order at the speaker.
 *
 * `send(value)` may return a promise; a failure goes to `onerror` and the next value still goes.
 * `busy` is true from a push until the last send has settled and its interval has passed.
 */
export function createThrottle(send, ms, onerror = () => {}) {
  let waiting = null // { value } boxed, so that any value can wait
  let busy = $state(false)

  async function run() {
    busy = true
    while (waiting) {
      const { value } = waiting
      waiting = null
      const started = Date.now()
      try {
        await send(value)
      } catch (error) {
        onerror(error)
      }
      const rest = started + ms - Date.now()
      if (rest > 0) await new Promise((resolve) => setTimeout(resolve, rest))
    }
    busy = false
  }

  return {
    push(value) {
      waiting = { value }
      if (!busy) run()
    },
    get busy() {
      return busy
    },
  }
}
