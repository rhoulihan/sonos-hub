import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

/** Build the SPA once per run, so the hubs serve the code under test. */
export default function build() {
  execFileSync('npm', ['run', 'build'], {
    cwd: fileURLToPath(new URL('..', import.meta.url)),
    stdio: ['ignore', 'ignore', 'inherit'], // build errors and warnings only
  })
}
