/**
 * The open draft's working copy and its one save path, as a seam other modules can reach
 * without importing the draft editor. The draft session
 * (pages/draft/model/session.ts) provides it for the editor's tabs:
 *
 * - Settings and Scenarios edit the working copy itself (`edit`), not a copy of their own, so
 *   their unsaved edits count in the one dirty state, the leave guard and the bar's Save, and
 *   survive switching tabs;
 * - a save from any tab (`savePatch`, through `useDraftPatchSave`) stores the whole working
 *   copy, the canvas's unsaved edits included, with one `If-Match`.
 */
import { createContext, useContext } from "react"

import type { DraftWithEtag } from "@/shared/api/builder/dto"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

/** The sections of the draft a tab changed; a missing key is unchanged. */
export interface DraftPatch {
  spec?: JsonObject
  scenarios?: JsonValue[]
  /** The draft's layout (Settings keeps display-only data there, such as menu labels). */
  layout?: JsonObject | null
}

/** The draft session's working copy and save path, as tabs and other modules reach it. */
export interface DraftSaveSeam {
  graphId: string
  /** The working copy every tab edits (unsaved edits of every tab included). */
  working: { spec: JsonObject; scenarios: JsonValue[]; layout?: JsonObject | null }
  /** The working copy differs from the draft as last loaded or saved (any tab's edits). */
  dirty: boolean
  /** Put a tab's edit into the working copy; the next save (from any tab) stores it. */
  edit: (patch: DraftPatch) => void
  /**
   * Apply what a tab changed (against `loaded`, the draft it was showing) to the working copy
   * and save that copy with `If-Match`. Resolves with the saved draft; rejects with the
   * `ApiError` (a 409 also opens the editor's conflict banner).
   */
  savePatch: (patch: DraftPatch, loaded: DraftWithEtag) => Promise<DraftWithEtag>
  /** Drop local edits and load the draft as stored now. */
  reload: () => Promise<void>
}

/** Provides the open draft's seam to everything under the draft editor. */
export const DraftSaveContext = createContext<DraftSaveSeam | null>(null)

/** The open draft's save path for `graphId`, or null outside its editor. */
export function useDraftSaveSeam(graphId: string): DraftSaveSeam | null {
  const seam = useContext(DraftSaveContext)

  return seam && seam.graphId === graphId ? seam : null
}
