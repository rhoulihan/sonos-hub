/**
 * The hub's live state: a WebSocket that receives the full SystemState on connect and on every
 * change. It reconnects forever, waiting each `backoff` step in turn (the last one repeats), and
 * starts the steps over once a socket opens.
 */
export function createLive({
  url,
  WebSocketImpl = WebSocket,
  backoff = [1000, 2000, 5000, 10000],
}) {
  let state = $state(null) // the last snapshot; kept while reconnecting
  let connected = $state(false)
  let socket = null
  let retry = null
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
    socket.onopen = () => {
      attempt = 0
      connected = true
    }
    socket.onmessage = (event) => {
      const message = JSON.parse(event.data)
      if (message.type === 'state') state = message.state
    }
    socket.onclose = () => {
      socket = null
      connected = false
      if (!closed) reconnectLater()
    }
  }

  function reconnectLater() {
    const delay = backoff[Math.min(attempt, backoff.length - 1)]
    attempt += 1
    retry = setTimeout(connect, delay)
  }

  connect()

  return {
    get state() {
      return state
    },
    get connected() {
      return connected
    },
    /** Close the socket for good: no more reconnects. */
    close() {
      closed = true
      clearTimeout(retry)
      socket?.close()
      connected = false
    },
  }
}
