/**
 * "Fit once the next arrangement is drawn": one flag with one owner. The canvas, the arrangement
 * and the bar ask for a fit; the fit itself takes the ask when it runs.
 */
import { useMemo, useRef } from "react"

/** Asks for a fit after the next drawing, and lets the fit take or drop the ask. */
export interface FitRequest {
  /** Fit again once the next arrangement is drawn. */
  ask: () => void
  /** Drops a pending ask: a stage zoom or the first fit took its place. */
  drop: () => void
  /** True when a fit was asked for; the ask is used up. */
  take: () => boolean
}

/** The canvas's fit request. The first drawing is always fitted. */
export function useFitRequest(): FitRequest {
  const pending = useRef(true)

  return useMemo(
    () => ({
      ask: () => {
        pending.current = true
      },
      drop: () => {
        pending.current = false
      },
      take: () => {
        const asked = pending.current

        pending.current = false

        return asked
      },
    }),
    [],
  )
}
