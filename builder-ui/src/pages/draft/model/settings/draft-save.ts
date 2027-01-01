/**
 * Saving a part of the open draft from the Settings and Scenarios tabs: `DraftPatchSave`.
 *
 * Inside the draft editor this goes through the draft session's one save path
 * (`model/draft-session.ts`): the sections the tab changed (against the draft it was showing) are
 * applied to the shared working copy, and that whole copy is saved with
 * `If-Match`, so unsaved canvas edits are saved too instead of being overwritten, and the
 * editor's one dirty state and conflict banner cover every tab. Outside the editor (no
 * session) it falls back to a full `PUT` of the patched draft as loaded.
 *
 * Either way the saved draft lands in the draft query, so every tab re-reads it, and a stale
 * `If-Match` (409) is returned as the error; the caller offers a reload.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"

import { useDraftSaveSeam, type DraftPatch } from "@/pages/draft/model/draft-session"
import { useApi } from "@/shared/api/builder/api-context"
import type { DraftWithEtag } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"
import { canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The sections a tab changed, as the draft session saves them. */
export type { DraftPatch }

/** Save a tab's changed sections: through the session in the editor, else a full `PUT`. */
export function useDraftPatchSave(graphId: string, current: DraftWithEtag) {
  const api = useApi()
  const client = useQueryClient()
  const seam = useDraftSaveSeam(graphId)

  return useMutation({
    mutationFn: (patch: DraftPatch) =>
      seam
        ? seam.savePatch(patch, current)
        : unwrap(
            api.saveDraft({
              graphId,
              etag: current.etag,
              body: {
                spec: patch.spec ?? current.draft.spec,
                layout: patch.layout !== undefined ? patch.layout : current.draft.layout,
                scenarios: patch.scenarios ?? current.draft.scenarios,
              },
            }),
          ),
    onSuccess: (saved) => {
      client.setQueryData(queryKeys.draft(graphId), saved)
      void client.invalidateQueries({ queryKey: queryKeys.graphs })
    },
  })
}

/** Re-read the draft from the server (after a conflict): the session's reload in the editor. */
export function useReloadDraft(graphId: string) {
  const client = useQueryClient()
  const seam = useDraftSaveSeam(graphId)

  return () =>
    seam ? seam.reload() : client.invalidateQueries({ queryKey: queryKeys.draft(graphId) })
}

interface DraftParts {
  spec: JsonObject
  scenarios: JsonValue[]
}

/** A tab's part of the open draft, with its setter and the shared dirty state. */
export interface DraftPart<T> {
  /** The part as the author has it now (unsaved edits included). */
  value: T
  set: (next: T) => void
  /** Any unsaved edit of the draft: this tab's, or (in the editor) another tab's. */
  draftDirty: boolean
}

interface UseDraftPartInput<K extends keyof DraftParts> {
  graphId: string
  draft: DraftWithEtag
  part: K
}

/**
 * The part of the open draft a tab edits (`spec` for Settings, `scenarios` for Scenarios).
 * Inside the draft editor it is the session's working copy: every edit lands there
 * at once, so the shared dirty state, the leave guard and the bar's Save cover it, and it
 * survives switching tabs. Outside the editor (no session) it is local state over the draft
 * as loaded.
 */
export function useDraftPart<K extends keyof DraftParts>({
  graphId,
  draft,
  part,
}: UseDraftPartInput<K>): DraftPart<DraftParts[K]> {
  const seam = useDraftSaveSeam(graphId)
  const parts: DraftParts = draft.draft
  const loaded = parts[part]
  const [local, setLocal] = useState<DraftParts[K]>(loaded)

  if (seam) {
    return {
      value: seam.working[part],
      set: (next) => seam.edit({ [part]: next }),
      draftDirty: seam.dirty,
    }
  }

  return { value: local, set: setLocal, draftDirty: canonical(local) !== canonical(loaded) }
}
