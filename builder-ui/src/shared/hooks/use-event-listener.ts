/**
 * Listens for an event on `window` or `document` while `enabled` (default on). The handler is read
 * when the event fires (the latest one, as of the last commit), so a new handler does not attach
 * the listener again; turning `enabled` off removes it. `capture` listens in the capture phase.
 * The target is named rather than passed, so nothing touches the DOM while rendering.
 */
import { useEffect } from "react"

import { useLatest } from "./use-latest"

export interface EventListenerOptions {
  capture?: boolean
  enabled?: boolean
}

export function useEventListener<K extends keyof WindowEventMap>(
  listener: {
    target: "window"
    type: K
    handler: (event: WindowEventMap[K]) => void
  } & EventListenerOptions,
): void
export function useEventListener<K extends keyof DocumentEventMap>(
  listener: {
    target: "document"
    type: K
    handler: (event: DocumentEventMap[K]) => void
  } & EventListenerOptions,
): void
export function useEventListener({
  target,
  type,
  handler,
  capture = false,
  enabled = true,
}: {
  target: "window" | "document"
  type: string
  handler: (event: Event) => void
} & EventListenerOptions): void {
  const latest = useLatest(handler)

  useEffect(() => {
    if (!enabled) return undefined

    const on: EventTarget = target === "window" ? window : document
    const listener = (event: Event) => latest.current(event)

    on.addEventListener(type, listener, capture)

    return () => on.removeEventListener(type, listener, capture)
  }, [target, type, capture, enabled, latest])
}
