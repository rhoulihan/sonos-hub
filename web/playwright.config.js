import { defineConfig, devices } from '@playwright/test'

// Each test starts its own hub in FAKE mode (e2e/hub.js) serving the SPA built by global-setup,
// so tests share no state and may run in parallel (one port per worker, from 8765).
export default defineConfig({
  testDir: 'e2e',
  testIgnore: 'screenshots.spec.js', // npm run screenshots (playwright.screenshots.config.js)
  globalSetup: './e2e/global-setup.js',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: 'list',
  // No service worker (public/sw.js) unless a test asks for one: page.route() can't see the
  // requests a worker makes.
  use: { trace: 'retain-on-failure', serviceWorkers: 'block' },
  projects: [{ name: 'chromium', use: { ...devices['Pixel 7'] } }],
})
