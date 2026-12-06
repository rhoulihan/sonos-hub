/**
 * Send the latest of a stream of values, such as a slider's while it is dragged, without flooding
 * the hub: one send at a time, at most one every `ms`, and the last value pushed is always sent.
 * A value pushed while a send is in flight, or less than `ms` after it started, waits; a newer
 * one replaces it. One send at a time also keeps the values in order at the speaker.
 *
 * `send(value)` may return a promise; a failure goes to `onerror` and the next value still goes.
 * `busy` is true from a push until the last send has settled and its interval has passed.
 * `dispose()` is for when the sender's owner goes away: a value still waiting is sent as soon as
 * the send in flight (if any) settles, without waiting out the interval, and no error is reported
 * from then on.
 */
export function createThrottle(send, ms, onerror = () => {}) {
  let waiting = null // { value } boxed, so that any value can wait
  let busy = $state(false)
  let disposed = false
  let wake = null // ends the wait for the interval early

  function pause(delay) {
    return new Promise((resolve) => {
      const timer = setTimeout(resolve, delay)
      wake = () => {
        clearTimeout(timer)
        resolve()
      }
    })
  }

  async function run() {
    busy = true
    while (waiting) {
      const { value } = waiting
      waiting = null
      const started = Date.now()
      try {
        await send(value)
      } catch (error) {
        if (!disposed) onerror(error)
      }
      const rest = started + ms - Date.now()
      if (rest > 0 && !disposed) await pause(rest)
      wake = null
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
    dispose() {
      disposed = true
      wake?.()
    },
  }
}
