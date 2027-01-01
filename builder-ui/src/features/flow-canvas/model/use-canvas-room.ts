/**
 * The room the flow is laid out for: the canvas's measured size (the palette left out; the side
 * column counted, so opening it never lays the flow out again), measured again on a resize once it
 * settles.
 */
import { useState, type RefObject } from "react"

import { useResizeObserver } from "@/shared/hooks/use-resize-observer"

import { canvasFor } from "./metrics"

/** A resize is measured once it settles. */
const RESIZE_MS = 150

/**
 * The canvas body's room as "WxH": null until measured, '' while too small to be the real canvas
 * (a 1600×1000 window is assumed then).
 */
export function useCanvasRoom(bodyRef: RefObject<HTMLDivElement | null>): string | null {
  const [room, setRoom] = useState<string | null>(null)

  useResizeObserver({
    ref: bodyRef,
    onResize: (body) => {
      const palette =
        body.querySelector<HTMLElement>('[data-testid="flow-palette"]')?.offsetWidth ?? 0
      const canvas = canvasFor({ width: body.clientWidth - palette, height: body.clientHeight })

      setRoom(canvas ? `${canvas.width}x${canvas.height}` : "")
    },
    debounceMs: RESIZE_MS,
  })

  return room
}
