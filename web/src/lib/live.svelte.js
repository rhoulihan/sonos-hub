/**
 * The hub's live state: a WebSocket that receives the full SystemState on connect and on every
 * change. It reconnects forever, waiting each `backoff` step in turn (the last one repeats), and
 * starts the steps over once a socket opens.
 *
 * The hub sends a ping when it has had nothing to say for 20 s, so any message is a sign of life:
 * after `silenceMs` without one the connection is taken for dead (a phone that slept, a Wi-Fi
 * change) and replaced at once. So is a socket that isn't open when the page becomes visible
 * again, rather than at the next retry.
 *
 * `reconnecting` is true from a failed or dropped connection until a socket opens again; unlike
 * `!connected` it is false while the very first attempt is under way, so the UI does not flash.
 *
 * With each state it keeps `sentAt`, the hub's clock when it sent it (the message's `now`, epoch
 * seconds; null from an older hub without one) and `receivedAtMs`, this screen's Date.now() when
 * it came: what trackPosition (dots/beat.js) needs to run a group's position on.
 */
export function createLive({
  url,
  WebSocketImpl = WebSocket,
  backoff = [1000, 2000, 5000, 10000],
  silenceMs = 45000,
  doc = document,
}) {
  let state = $state(null) // the last snapshot; kept while reconnecting
  let sentAt = $state(null)
  let receivedAtMs = $state(null)
  let connected = $state(false)
  let reconnecting = $state(false)
  let socket = null
  let retry = null
  let watchdog = null // replaces a silent socket
  let attempt = 0
  let closed = false

  function connect() {
    retry = null
    try {
      socket = new WebSocketImpl(url)
    } catch {
      reconnectLater() // e.g. a malformed url: keep trying, as for a dropped socket
      return
    }
    heard()
    socket.onopen = () => {
      heard()
      attempt = 0
      connected = true
      reconnecting = false
    }
    socket.onmessage = (event) => {
      heard()
      const message = JSON.parse(event.data)
      if (message.type === 'state') {
        state = message.state
        sentAt = Number.isFinite(message.now) ? message.now : null
        receivedAtMs = Date.now()
      }
    }
    socket.onclose = () => {
      clearTimeout(watchdog)
      socket = null
      connected = false
      if (!closed) reconnectLater()
    }
  }

  function reconnectLater() {
    reconnecting = true
    const delay = backoff[Math.min(attempt, backoff.length - 1)]
    attempt += 1
    retry = setTimeout(connect, delay)
  }

  /** Give up on the current socket, if any, and connect again now. */
  function reconnectNow() {
    clearTimeout(retry)
    clearTimeout(watchdog)
    if (socket) {
      socket.onopen = socket.onmessage = socket.onclose = null // its late close starts nothing
      socket.close()
      socket = null
    }
    connected = false
    reconnecting = true
    connect()
  }

  function heard() {
    clearTimeout(watchdog)
    watchdog = setTimeout(reconnectNow, silenceMs)
  }

  function visibilityChanged() {
    if (doc.visibilityState === 'visible' && !connected) reconnectNow()
  }

  doc?.addEventListener('visibilitychange', visibilityChanged)
  connect()

  return {
    get state() {
      return state
    },
    /** The hub's clock (epoch s) when it sent the state; null if it didn't say. */
    get sentAt() {
      return sentAt
    },
    /** This screen's Date.now() when the state came; null before the first. */
    get receivedAtMs() {
      return receivedAtMs
    },
    get connected() {
      return connected
    },
    get reconnecting() {
      return reconnecting
    },
    /** Close the socket for good: no more reconnects. */
    close() {
      closed = true
      doc?.removeEventListener('visibilitychange', visibilityChanged)
      clearTimeout(retry)
      clearTimeout(watchdog)
      socket?.close()
      connected = false
      reconnecting = false
    },
  }
}
