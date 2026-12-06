import { flushSync } from 'svelte'

/**
 * For tests: record each value `read()` returns, as a component would see it change.
 * Returns the list of values seen and a `stop()` to dispose of the effect.
 */
export function watch(read) {
  const seen = []
  const stop = $effect.root(() => {
    $effect(() => {
      seen.push(read())
    })
  })
  flushSync()
  return { seen, stop }
}
