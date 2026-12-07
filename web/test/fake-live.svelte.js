/**
 * For component tests: a stand-in for createLive() whose state the test sets. Each state "came"
 * at Date.now() when set, sent by a hub that said nothing of its clock (sentAt null) unless the
 * test gives `sentAt`.
 */
export function fakeLive(initial, { sentAt = null } = {}) {
  let state = $state(initial)
  let sent = $state(sentAt)
  let receivedAtMs = $state(Date.now())
  let reconnecting = $state(false)
  return {
    get state() {
      return state
    },
    get sentAt() {
      return sent
    },
    get receivedAtMs() {
      return receivedAtMs
    },
    set(next, { sentAt = null } = {}) {
      state = next
      sent = sentAt
      receivedAtMs = Date.now()
    },
    connected: true,
    get reconnecting() {
      return reconnecting
    },
    setReconnecting(value) {
      reconnecting = value
    },
  }
}
