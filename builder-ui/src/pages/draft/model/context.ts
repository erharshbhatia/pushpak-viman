import { useOutletContext } from "react-router-dom"

import type { BuilderCatalog } from "@/entities/flow"
import type { DraftWithEtag } from "@/shared/api/builder/dto"

import type { DraftSession } from "./session"

/** What every draft tab gets from the draft editor layout. */
export interface DraftContext {
  graphId: string
  /** The draft as last loaded or saved (with its ETag). */
  draft: DraftWithEtag
  catalog: BuilderCatalog
  /**
   * The working session: `session.working` is the author's current copy (unsaved
   * edits included); a tab that edits hands its changes over with `session.update(...)` and
   * the shared Save button stores them with `If-Match`.
   */
  session: DraftSession
  /** The header's status spot: a tab shows its own line there ("37 steps"), through a portal. */
  statusSlot: HTMLElement | null
}

/** The draft editor's context, inside any of its tabs. */
export function useDraftContext(): DraftContext {
  // DraftLayout always renders the tabs' <Outlet> with a DraftContext.
  return useOutletContext<DraftContext>()
}
