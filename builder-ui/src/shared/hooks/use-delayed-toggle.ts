/**
 * A flag with hover intent: it turns on after `openDelayMs` and off after `closeDelayMs`, so
 * passing over a target briefly, or grazing its edge on the way out, does not flip it. Setting it
 * the other way cancels the pending change. `immediate` skips the wait. The pending timer is
 * cleared on unmount.
 */
import { useCallback, useEffect, useRef, useState } from "react"

export function useDelayedToggle(
  openDelayMs: number,
  closeDelayMs = 0,
): [boolean, (on: boolean, immediate?: boolean) => void] {
  const [on, setOn] = useState(false)
  const timer = useRef<number | null>(null)
  const cancel = useCallback(() => {
    if (timer.current !== null) window.clearTimeout(timer.current)

    timer.current = null
  }, [])

  useEffect(() => cancel, [cancel])
  const toggle = useCallback(
    (next: boolean, immediate = false) => {
      cancel()

      const wait = next ? openDelayMs : closeDelayMs

      if (immediate || wait <= 0) return setOn(next)

      timer.current = window.setTimeout(() => setOn(next), wait)
    },
    [cancel, openDelayMs, closeDelayMs],
  )

  return [on, toggle]
}
