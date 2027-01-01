import { useCallback, useState, type ReactNode } from "react"

import { useConsoleScope } from "@/shared/hooks/use-console-scope"
import { useDelayedToggle } from "@/shared/hooks/use-delayed-toggle"
import { SidebarRailContext } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/shared/ui/sidebar"
import { TooltipProvider } from "@/shared/ui/tooltip"
import { Wordmark } from "@/shared/ui/wordmark"

import { ConsoleSidebar } from "./ConsoleSidebar"
import type { SidebarPeek } from "./use-sidebar-peek"

/**
 * The console frame: the grey sidebar on the left and the page on the
 * canvas. There is no top bar. Below 768px the sidebar becomes a drawer opened from a small bar
 * at the top. Pages lay out their own area; most use ConsoleContent. The sidebar starts as its
 * icon rail on every page. On a Build page (useSidebarRail) expanding it lasts until the page is
 * left; on the other pages it stays expanded from page to page until collapsed. Hovering a
 * collapsed sidebar (or tabbing into it) opens it over the page for a look ("peek"); leaving it
 * closes it again, and "Keep the menu open" pins it.
 */
export function ConsoleShell({ children }: { children: ReactNode }) {
  useConsoleScope()

  const [open, setOpen] = useState(false)
  const [railPages, setRailPages] = useState(0)
  const [openOnRail, setOpenOnRail] = useState(false)
  const onRail = railPages > 0
  // Opening waits a moment, so passing over the rail on the way elsewhere does not open it.
  const [peek, setPeek] = useDelayedToggle(PEEK_DELAY_MS, PEEK_LEAVE_DELAY_MS)
  const pinned = onRail ? openOnRail : open
  const setPinned = onRail ? setOpenOnRail : setOpen
  // A peek only lays a collapsed sidebar over the page: once the sidebar is open for good (a
  // page that keeps it open, or pinned), the page makes room for it at once.
  const peeking = peek && !pinned

  const register = useCallback(() => {
    setRailPages((n) => n + 1)

    return () => {
      setRailPages((n) => n - 1)
      setOpenOnRail(false)
      setPeek(false, true)
    }
  }, [setPeek])

  const peekControl: SidebarPeek = {
    open: () => setPeek(!pinned),
    close: () => setPeek(false),
  }
  const pin = () => {
    setPeek(false, true)
    setPinned(true)
  }

  return (
    <TooltipProvider>
      <SidebarRailContext value={register}>
        <SidebarProvider
          className={cn(
            "min-h-svh bg-sidebar",
            // A peek lays the sidebar over the page: its room in the layout stays the rail's.
            "data-peek:[&_[data-slot=sidebar-container]]:z-40 data-peek:[&_[data-slot=sidebar-container]]:shadow-lg data-peek:[&_[data-slot=sidebar-gap]]:w-(--sidebar-width-icon)",
          )}
          data-peek={peeking ? "" : undefined}
          open={pinned || peeking}
          onOpenChange={(next) => {
            setPeek(false, true)
            setPinned(next)
          }}
        >
          <ConsoleSidebar peek={peeking} peekControl={peekControl} onPin={pin} />
          <SidebarInset className="bg-canvas">
            <div className="flex items-center gap-3 border-b border-border bg-sidebar px-4 py-2 md:hidden">
              <SidebarTrigger aria-label="Open the menu" />
              <Wordmark size="monogram" />
            </div>
            {children}
          </SidebarInset>
        </SidebarProvider>
      </SidebarRailContext>
    </TooltipProvider>
  )
}

/** How long the pointer rests on the collapsed sidebar before it opens for a look. */
const PEEK_DELAY_MS = 120

/** How long the pointer may be away before it closes, so grazing the edge does not flicker it. */
const PEEK_LEAVE_DELAY_MS = 180
