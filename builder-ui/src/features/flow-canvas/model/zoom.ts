/**
 * The canvas's current zoom, kept outside React state. React Flow reports it on every frame of
 * a zoom; each reader subscribes to the value it derives from it, so a frame re-renders only the
 * readers whose value changed (the bar's percent), not the whole canvas.
 */
import { useSyncExternalStore } from "react"

/** The zoom, read and set outside React, with subscribers told of each change. */
export interface ZoomStore {
  get: () => number
  set: (zoom: number) => void
  subscribe: (listener: () => void) => () => void
}

export function createZoomStore(initial: number): ZoomStore {
  let zoom = initial
  const listeners = new Set<() => void>()

  return {
    get: () => zoom,
    set: (next) => {
      if (next === zoom) return

      zoom = next

      for (const listener of listeners) listener()
    },
    subscribe: (listener) => {
      listeners.add(listener)

      return () => listeners.delete(listener)
    },
  }
}

/** A value read from the zoom (a primitive); the component re-renders only when it changes. */
export function useZoomValue<T extends number | boolean>(
  store: ZoomStore,
  read: (zoom: number) => T,
): T {
  return useSyncExternalStore(store.subscribe, () => read(store.get()))
}
