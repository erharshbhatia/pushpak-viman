/**
 * Ctrl/⌘ + `key` (compared with `event.key` as is, so "s" is not "S") on `window`: the browser's
 * own action is prevented and `handler` runs. Shift and Alt are not checked. With `notInFields`
 * the key does nothing while typing, so a field keeps its own meaning for it (Ctrl/⌘ B: bold).
 */
import { useEventListener } from "./use-event-listener"

/** Whether a key pressed on `target` goes to a text field (an input, textarea, select, editor). */
function inField(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || target.closest("input, textarea, select") !== null)
  )
}

export function useHotkey({
  key,
  handler,
  notInFields = false,
}: {
  key: string
  handler: (event: KeyboardEvent) => void
  notInFields?: boolean
}): void {
  useEventListener({
    target: "window",
    type: "keydown",
    handler: (event) => {
      if (notInFields && inField(event.target)) return

      if ((event.metaKey || event.ctrlKey) && event.key === key) {
        event.preventDefault()
        handler(event)
      }
    },
  })
}
