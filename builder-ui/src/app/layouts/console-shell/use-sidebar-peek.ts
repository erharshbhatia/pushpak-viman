/**
 * How the collapsed sidebar opens over the page for a look ("peek") and lets go again. The shell
 * owns the peek flag and its delays; this hook turns what happens on the sidebar (the pointer and
 * keyboard focus) into those calls.
 */
import { useRef, type FocusEvent } from "react"

/** What the shell lets the sidebar ask for. */
export interface SidebarPeek {
  /** Open after the hover pause. */
  open: () => void
  /** Close after the leave pause. */
  close: () => void
}

export function useSidebarPeek(peek: SidebarPeek) {
  const root = useRef<HTMLDivElement>(null)

  return {
    root,
    onMouseEnter: peek.open,
    onMouseLeave: () => {
      // Keyboard focus on the menu keeps it open.
      if (!root.current?.querySelector(":focus-visible")) peek.close()
    },
    onFocus: peek.open,
    onBlur: (event: FocusEvent<HTMLDivElement>) => {
      const next = event.relatedTarget

      if (next instanceof Node && event.currentTarget.contains(next)) return

      if (!event.currentTarget.matches(":hover")) peek.close()
    },
  }
}
