import type { ReactFlowInstance } from "@xyflow/react"
import { useEffect, type RefObject } from "react"

export const MIN_ZOOM = 0.05
export const MAX_ZOOM = 2
/** A mouse wheel's notch reports at least this many px; a trackpad's pinch reports a few. */
const NOTCH_PX = 50
/** The zoom's power of two per px, as React Flow uses for a plain wheel. */
const PER_PX = 0.002

/**
 * Ctrl + a mouse wheel's notch zooms one step, about the pointer. On macOS a trackpad's pinch
 * arrives as Ctrl + wheel, so React Flow multiplies every such event by ten: right for a pinch,
 * but one notch of a mouse then falls to the smallest zoom. Pinches are left to React Flow.
 */
export function useNotchZoom(
  pane: RefObject<HTMLElement | null>,
  flow: RefObject<ReactFlowInstance | null>,
): void {
  useEffect(() => {
    const el = pane.current

    if (!el) return undefined

    const onWheel = (event: WheelEvent) => {
      const rf = flow.current
      const notch = event.deltaMode === WheelEvent.DOM_DELTA_PIXEL && Math.abs(event.deltaY)

      if (!rf || !event.ctrlKey || !notch || notch < NOTCH_PX) return

      event.preventDefault()
      event.stopPropagation()
      const { x, y, zoom } = rf.getViewport()
      const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom * 2 ** (-event.deltaY * PER_PX)))
      const box = el.getBoundingClientRect()
      const [px, py] = [event.clientX - box.left, event.clientY - box.top]
      const grown = next / zoom

      void rf.setViewport({ x: px - (px - x) * grown, y: py - (py - y) * grown, zoom: next })
    }

    // Before React Flow's own listener, and able to stop the page's zoom.
    el.addEventListener("wheel", onWheel, { capture: true, passive: false })

    return () => el.removeEventListener("wheel", onWheel, { capture: true })
  }, [pane, flow])
}
