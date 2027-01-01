/**
 * The "?" the app puts next to a panel, a node editor, an edge or a field. It is a
 * link to the guide entry (`/help/<topic>#<anchor>`); a plain click opens that entry in the
 * help drawer, so an open draft is never left, and a modified click (new tab) follows the
 * link. Holds no help text, so it costs nothing until it is used.
 */
import { createContext, useContext, type MouseEvent } from "react"

import { helpHref } from "../lib/refs"
import type { HelpRef } from "../model/types"

/** What a "?" can ask of the drawer: open an entry. */
export interface HelpDrawerApi {
  open: (ref: HelpRef) => void
}

/** The drawer's API, or null outside the provider (a "?" then just links to the guide). */
export const HelpDrawerContext = createContext<HelpDrawerApi | null>(null)

/** The drawer's API, or null when no drawer is provided. */
export function useHelpDrawer(): HelpDrawerApi | null {
  return useContext(HelpDrawerContext)
}

/** The "?" link to a guide entry; a plain click opens it in the drawer. */
export function HelpLink({ to, label, testId }: { to: HelpRef; label: string; testId?: string }) {
  const drawer = useHelpDrawer()
  const href = helpHref(to)
  const onClick = (event: MouseEvent<HTMLAnchorElement>) => {
    if (
      !drawer ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      event.button !== 0
    )
      return

    event.preventDefault()
    event.stopPropagation()
    drawer.open(to)
  }

  return (
    <a
      className="help-link"
      href={href}
      target="_blank"
      rel="noreferrer"
      aria-label={`Help: ${label}`}
      title={`Help: ${label}`}
      data-testid={testId}
      data-help-ref={to.anchor ? `${to.topic}#${to.anchor}` : to.topic}
      onClick={onClick}
    >
      ?
    </a>
  )
}
