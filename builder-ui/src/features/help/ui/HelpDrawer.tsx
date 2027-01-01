/**
 * The help drawer: a panel docked on the right showing one guide entry, opened by any "?"
 * (`HelpLink`). The page narrows beside it (builder.css), so the form it explains stays usable.
 * The provider sits in the app shell; the panel and the guide content load lazily on the
 * first "?" click, so the first page never carries them. Esc or × closes it.
 */
import { lazy, Suspense, useCallback, useMemo, useRef, useState, type ReactNode } from "react"

import { useEventListener } from "@/shared/hooks/use-event-listener"

import type { HelpRef } from "../model/types"
import { HelpDrawerContext, type HelpDrawerApi } from "./HelpLink"

const DrawerPanel = lazy(() => import("./DrawerPanel"))

/** Holds the drawer's open entry and draws the drawer beside the page while one is open. */
export function HelpDrawerProvider({ children }: { children: ReactNode }) {
  const [ref, setRef] = useState<HelpRef | null>(null)
  // The "?" that opened the drawer gets the focus back when it closes (keyboard users).
  const opener = useRef<HTMLElement | null>(null)
  const close = useCallback(() => {
    setRef(null)
    opener.current?.focus()
    opener.current = null
  }, [])
  const api: HelpDrawerApi = useMemo(
    () => ({
      open: (next: HelpRef) => {
        // The latest "?" outside the drawer (links inside it keep the original opener).
        const active = document.activeElement

        if (active instanceof HTMLElement && !active.closest(".help-drawer"))
          opener.current = active

        setRef(next)
      },
    }),
    [],
  )

  useEventListener({
    target: "window",
    type: "keydown",
    handler: (e) => {
      // An Esc another widget handled (a completion list) does not close the drawer.
      if (e.key === "Escape" && !e.defaultPrevented) close()
    },
    enabled: ref !== null,
  })

  return (
    <HelpDrawerContext.Provider value={api}>
      {children}
      {ref && (
        <aside className="help-drawer" aria-label="Help" data-testid="help-drawer">
          <Suspense fallback={<p className="muted help-drawer-body">Loading help…</p>}>
            <DrawerPanel at={ref} onNavigate={setRef} onClose={close} />
          </Suspense>
        </aside>
      )}
    </HelpDrawerContext.Provider>
  )
}
