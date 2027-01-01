/**
 * A ref callback that focuses its element once, when the element mounts, in place of
 * `autoFocus`. It is a module-level function, so React never sees a new ref and calls it again.
 */
export function focusOnMount(node: HTMLElement | null) {
  node?.focus()
}
