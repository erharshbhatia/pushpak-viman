/**
 * Pages that want the room — every Build page and the pages opened from them (workflows, live
 * workflows, test chat, connections, a workflow, a version, compare) — show the console sidebar as
 * its icon rail while they are open. Expanding it there lasts until the page is left; the
 * sidebar's own setting elsewhere is untouched. The console shell provides the context; outside
 * it the hook does nothing.
 */
import { createContext, useContext, useEffect } from "react"

/** Registers a page that wants the rail; returns the call that unregisters it. */
export const SidebarRailContext = createContext<(() => () => void) | null>(null)

/** Show the sidebar as its icon rail while this page is mounted. */
export function useSidebarRail(): void {
  const register = useContext(SidebarRailContext)

  useEffect(() => register?.(), [register])
}
