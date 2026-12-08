import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtempSync, rmSync } from 'node:fs'
import { connect } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test as base, expect } from '@playwright/test'

const repo = fileURLToPath(new URL('../../', import.meta.url))

/** A running hub: its URL, and its REST API for setting up and checking a test. */
class Hub {
  constructor(url) {
    this.url = url
  }

  async request(method, path, body) {
    const init = { method }
    if (body !== undefined) {
      init.headers = { 'Content-Type': 'application/json' }
      init.body = JSON.stringify(body)
    }
    const response = await fetch(this.url + path, init)
    if (!response.ok) throw new Error(`${method} ${path}: ${response.status}`)
    const text = await response.text()
    return text ? JSON.parse(text) : null
  }

  state() {
    return this.request('GET', '/api/state')
  }

  /** The room called `name`, as the hub has it now. */
  async room(name) {
    const { rooms } = await this.state()
    return Object.values(rooms).find((r) => r.name === name)
  }

  /** The group room `name` is in, as the hub has it now. */
  async groupOf(name) {
    const { rooms, groups } = await this.state()
    return groups.find((g) => g.room_uuids.some((u) => rooms[u].name === name))
  }
}

/** This process's environment without any SONOS_HUB_* setting: the hub gets only the test's. */
const inherited = Object.fromEntries(
  Object.entries(process.env).filter(([name]) => !name.startsWith('SONOS_HUB_')),
)

/**
 * Every test gets a fresh hub, so no test depends on another: the real backend in FAKE mode (the
 * placeholder home, in memory) on its own empty database, serving the SPA that global-setup built.
 * It runs in its own temp dir, so the repo's .env (the owner's real home) is never read.
 */
export const test = base.extend({
  // More SONOS_HUB_* settings for the test's hub (test.use({ hubEnv: {...} })).
  hubEnv: [{}, { option: true }],
  hub: async ({ hubEnv }, use, testInfo) => {
    const port = 8765 + testInfo.parallelIndex
    if (await answers(port)) throw new Error(`port ${port} is taken: stop whatever runs there`)
    const dir = mkdtempSync(join(tmpdir(), 'sonos-hub-e2e-'))
    const hub = spawn('uv', ['run', '--project', repo, 'sonos-hub'], {
      cwd: dir,
      env: {
        ...inherited,
        SONOS_HUB_FAKE: '1',
        SONOS_HUB_PORT: String(port),
        SONOS_HUB_DB_PATH: join(dir, 'hub.db'),
        SONOS_HUB_STATIC_DIR: join(repo, 'web/dist'),
        ...hubEnv,
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    let log = ''
    hub.stdout.on('data', (chunk) => (log += chunk))
    hub.stderr.on('data', (chunk) => (log += chunk))
    hub.on('error', (error) => (log += `\n${error}`)) // e.g. uv not on PATH: no exit follows
    try {
      const url = `http://127.0.0.1:${port}`
      await upOrExited(url, hub, () => log)
      await use(new Hub(url))
    } finally {
      await stop(hub)
      rmSync(dir, { recursive: true, force: true })
      if (testInfo.status !== testInfo.expectedStatus) {
        await testInfo.attach('hub.log', { body: log, contentType: 'text/plain' })
      }
    }
  },
  baseURL: async ({ hub }, use) => use(hub.url),
  // Any uncaught error in the page fails the test.
  page: async ({ page }, use) => {
    const errors = []
    page.on('pageerror', (error) => errors.push(error))
    await use(page)
    expect(errors, 'uncaught errors in the page').toEqual([])
  },
})

function answers(port) {
  return new Promise((resolve) => {
    const socket = connect(port, '127.0.0.1')
    socket.once('connect', () => {
      socket.destroy()
      resolve(true)
    })
    socket.once('error', () => resolve(false))
  })
}

const running = (child) =>
  child.pid !== undefined && child.exitCode === null && child.signalCode === null

/** SIGTERM, then SIGKILL if the hub has not exited within `graceMs`. */
async function stop(hub, graceMs = 5000) {
  if (!running(hub)) return
  const exited = once(hub, 'exit')
  hub.kill('SIGTERM')
  const kill = setTimeout(() => hub.kill('SIGKILL'), graceMs)
  await exited
  clearTimeout(kill)
}

async function upOrExited(url, hub, log, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      if ((await fetch(`${url}/api/health`)).ok) return
    } catch {
      // not listening yet
    }
    if (!running(hub)) throw new Error(`the hub is not running:\n${log()}`)
    await new Promise((resolve) => setTimeout(resolve, 50))
  }
  throw new Error(`the hub did not start within ${timeoutMs} ms:\n${log()}`)
}
