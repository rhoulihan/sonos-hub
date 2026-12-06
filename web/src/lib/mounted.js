import { onDestroy } from 'svelte'

/**
 * For a component's async work. Call it while the component initialises; the function it returns
 * says whether the component is still mounted. Ask it after an await, so a late reply never
 * navigates from, reads for or focuses a page that has gone.
 */
export function trackMounted() {
  let mounted = true
  onDestroy(() => (mounted = false))
  return () => mounted
}
