/** `Date.now()`, refreshed every `ms` while `active` (default on): countdowns and elapsed times. */
import { useEffect, useState } from "react"

export function useNow(ms: number, active = true): number {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!active) return undefined

    const timer = window.setInterval(() => setNow(Date.now()), ms)

    return () => window.clearInterval(timer)
  }, [ms, active])

  return now
}
