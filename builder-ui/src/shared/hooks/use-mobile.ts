import { useSyncExternalStore } from "react"

/** Below the `md` breakpoint (768px) the console menu becomes a drawer. */
const MOBILE_QUERY = "(max-width: 767px)"

function subscribe(onChange: () => void): () => void {
  const query = window.matchMedia(MOBILE_QUERY)

  query.addEventListener("change", onChange)

  return () => query.removeEventListener("change", onChange)
}

function isMobileNow(): boolean {
  return window.matchMedia(MOBILE_QUERY).matches
}

/** Whether the viewport is narrower than 768px; follows resizes. */
export function useIsMobile(): boolean {
  return useSyncExternalStore(subscribe, isMobileNow, () => false)
}
