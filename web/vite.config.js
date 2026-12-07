import { svelte } from '@sveltejs/vite-plugin-svelte'
import legacy from '@vitejs/plugin-legacy'
import { defineConfig } from 'vite'

// The hub during development: `uv run sonos-hub` (SONOS_HUB_FAKE=1 for no speakers).
const hub = 'http://localhost:8080'

export default defineConfig({
  // Chrome 69 is the Samsung Tizen TV browser: it gets the legacy (nomodule) bundle.
  plugins: [svelte(), legacy({ targets: ['chrome >= 69'] })],
  server: {
    proxy: {
      '/api': hub,
      '/ws': { target: hub, ws: true },
    },
  },
  // Tests run Svelte's browser build, so runes are compiled as they ship: reactive.
  resolve: process.env.VITEST ? { conditions: ['browser'] } : undefined,
  // e2e/ holds the Playwright tests (npm run e2e).
  test: { environment: 'jsdom', include: ['src/**/*.test.js', 'test/**/*.test.js'] },
})
