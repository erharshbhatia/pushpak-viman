/**
 * Fit (the whole flow in the canvas, clear of the overlay, by the same formula the layout numbers
 * use), done once a new arrangement is drawn when one was asked for; an edit keeps the view. A
 * stage opened from the stage view is zoomed to instead.
 */
import type { ReactFlowInstance } from "@xyflow/react"
import { useCallback, useEffect, type RefObject } from "react"

import type { Laid } from "./layout"
import { fitZoomFor, TOP_RESERVE } from "./metrics"
import { stageBounds, type FlowFrame, type Rect } from "./stage-frames"
import type { FitRequest } from "./use-fit-request"
import type { ZoomStore } from "./zoom"

export interface FitInput {
  flowRef: RefObject<ReactFlowInstance | null>
  stageRef: RefObject<HTMLDivElement | null>
  laid: Laid | null
  bounds: Rect | null
  frames: readonly FlowFrame[]
  /** Screen px the overlay takes on the canvas's right. */
  overlayRight: number
  zoomStore: ZoomStore
  setFitZoom: (zoom: number) => void
  setReady: (ready: boolean) => void
  /** A stage opened from the stage view, to zoom to once it is drawn. */
  zoomStageRef: RefObject<string | null>
  /** The ask for a fit once the next arrangement is drawn; this hook takes it. */
  fitRequest: FitRequest
  /** The last step brought into view; a small canvas goes back to it after a Fit. */
  panDoneRef: RefObject<number>
  compact: boolean
}

/** Fit now (animated over `duration` ms), and what React Flow calls once it is ready. */
export interface Fit {
  fitNow: (duration?: number) => void
  onReady: (inst: ReactFlowInstance) => void
}

/** Fits the flow when asked to, and once React Flow is ready. */
export function useFit(input: FitInput): Fit {
  const { flowRef, stageRef, laid, bounds, frames, overlayRight, zoomStore, setFitZoom, setReady } =
    input
  const { zoomStageRef, fitRequest, panDoneRef, compact } = input
  const fitTo = useCallback(
    (inst: ReactFlowInstance, duration = 0): number => {
      const el = stageRef.current

      if (!el || !laid) return 1

      const w = el.clientWidth - overlayRight
      const h = el.clientHeight - TOP_RESERVE
      const {
        width,
        height,
        x: x0,
        y: y0,
      } = bounds ?? { x: 0, y: 0, width: laid.width, height: laid.height }
      const z = fitZoomFor({ width, height, canvas: { width: w, height: h } })

      void inst.setViewport(
        {
          x: (w - width * z) / 2 - x0 * z,
          y: TOP_RESERVE + (h - height * z) / 2 - y0 * z,
          zoom: z,
        },
        { duration },
      )

      return z
    },
    [laid, bounds, overlayRight, stageRef],
  )

  const fitNow = useCallback(
    (duration = 0) => {
      if (!flowRef.current) return

      const z = fitTo(flowRef.current, duration)

      setFitZoom(z)
      zoomStore.set(z)
    },
    [fitTo, zoomStore, flowRef, setFitZoom],
  )

  useEffect(() => {
    if (!laid || !flowRef.current) return

    const stage = zoomStageRef.current
    const frame = stage ? stageBounds(frames, stage) : null

    if (frame) {
      zoomStageRef.current = null
      fitRequest.drop()
      void flowRef.current.fitBounds(frame, { padding: 0.15, duration: 200 })

      return
    }

    if (!fitRequest.take()) return

    fitNow()

    // A small canvas that follows a run goes back to its step after a resize fitted it again.
    if (compact) panDoneRef.current = 0
  }, [laid, frames, fitNow, compact, flowRef, zoomStageRef, fitRequest, panDoneRef])

  const onReady = useCallback(
    (inst: ReactFlowInstance) => {
      flowRef.current = inst
      fitRequest.drop()
      fitNow()
      // A step asked for before the canvas was ready: the view moves to it now.
      setReady(true)
    },
    [fitNow, flowRef, fitRequest, setReady],
  )

  return { fitNow, onReady }
}
