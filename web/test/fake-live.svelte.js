/** For component tests: a stand-in for createLive() whose state the test sets. */
export function fakeLive(initial) {
  let state = $state(initial)
  return {
    get state() {
      return state
    },
    set(next) {
      state = next
    },
    connected: true,
    reconnecting: false,
  }
}
