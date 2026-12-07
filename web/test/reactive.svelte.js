/** For component tests: props a test can change after mount, as a parent would. */
export function reactive(initial) {
  const props = $state(initial)
  return props
}
