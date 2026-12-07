import { defineConfig } from '@playwright/test'
import base from './playwright.config.js'

// `npm run screenshots`: regenerates the README's screenshots in docs/images from a FAKE-mode hub
// (the placeholder home). Kept out of `npm run e2e`, so a test run never rewrites them.
export default defineConfig({
  ...base,
  testMatch: 'screenshots.spec.js',
  testIgnore: [],
  projects: [{ name: 'chromium', use: { browserName: 'chromium', colorScheme: 'light' } }],
})
