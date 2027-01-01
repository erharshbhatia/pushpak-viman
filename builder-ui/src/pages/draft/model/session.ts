/**
 * The open draft as a working session: the copy last loaded or saved (`server`, with
 * its ETag), the author's working copy, dirty state, and the lifecycle actions:
 *
 * - save: `PUT /drafts/{id}` with `If-Match: <etag>`. A stale tag (409)
 *   never overwrites blindly: the session reads the latest draft and merges
 *   field by field (`merge.ts`). When the two saves touched different fields the merge
 *   is saved at once ("both changes kept"); only fields both changed differently enter
 *   `conflict`, which offers keeping mine or theirs on those fields (everything else merged),
 *   "reload theirs" (drop local edits) or "overwrite" (the whole working copy).
 * - discard: `DELETE /drafts/{id}` with `If-Match` (a conflict is reported the same way).
 * - validate: the stored draft (`POST /drafts/{id}/validate`) when nothing is unsaved, else the
 *   working document (`POST /validate`), so diagnostics always describe what the author sees.
 *
 * The canvas hands its latest edits over through `update` and registers a `flush` so a save
 * includes edits still inside its debounce window; Settings and Scenarios write their edits
 * straight into the working copy through `edit`.
 *
 * Every edit, save and validation of the working copy works out what the author never types
 * (`settings/derive.ts`): `graph.connectors` from the tools and types used.
 */
import { useQueryClient } from "@tanstack/react-query"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import { pathName, anchorFindings } from "@/entities/flow"
import type { DraftPatch, DraftSaveSeam } from "@/pages/draft/model/draft-session"
import { loadFlowFacts } from "@/pages/draft/model/flow-facts"
import { useApi } from "@/shared/api/builder/api-context"
import type { DraftWithEtag, Validation } from "@/shared/api/builder/dto"
import { ApiError } from "@/shared/api/builder/errors"
import type { ApiResult } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"
import type { JsonObject } from "@/shared/lib/json"

import { localProblems } from "./graph/local-checks"
import { applyPatch, isDirty, type WorkingCopy } from "./graph/session"
import { mergeCopies, type MergeResult } from "./merge"
import { useSpecDeriver } from "./settings/derive"
import { migrateMenuLabels } from "./settings/menu-labels"

/** A save refused before sending: some canvas field does not decode. */
export const NOT_DECODABLE = "NOT_DECODABLE"

/** A save or discard the server refused, with what is stored now. */
export interface Conflict {
  /** The refusal (409 CONFLICT, or a vanished draft). */
  error: ApiError
  /** The draft as stored now (null when it no longer exists). */
  latest: DraftWithEtag | null
  /** What was refused. */
  action: "save" | "discard"
  /** A save's merge with the latest draft; its `conflicts` are what both changed differently. */
  merge: MergeResult | null
}

/** A save that went through after merging another save made in between. */
export interface MergedSave {
  /** The other save's revision and author. */
  revision: number
  by: string
}

/** The last validation's result, and which copy it checked. */
export interface ValidationRun {
  result: Validation
  /** `draft`: the stored revision; `document`: the unsaved working copy. */
  of: "draft" | "document"
  revision: number
}

/** The open draft's working session: its copies, state and lifecycle actions. */
export interface DraftSession extends DraftSaveSeam {
  graphId: string
  server: DraftWithEtag
  working: WorkingCopy
  dirty: boolean
  /** Bumped when the working copy is replaced from outside the canvas (reload): remount it. */
  loadKey: number
  busy: "saving" | "discarding" | "validating" | "reloading" | null
  /** Fields that do not decode (nothing is saved while any exist). */
  problems: string[]
  conflict: Conflict | null
  error: ApiError | null
  validation: ValidationRun | null
  /** A newer revision saved elsewhere (seen on a background refetch), not yet loaded. */
  newerElsewhere: number | null
  /** A node to open, at a field when a finding is about one. */
  focus: { nodeId: string; field?: readonly (string | number)[]; seq: number } | null
  /** The last save merged someone else's save (both changes kept). */
  merged: MergedSave | null
  update: (change: Partial<WorkingCopy>, problems?: string[]) => void
  registerFlush: (
    flush: () => (Partial<WorkingCopy> & { problems?: string[] }) | null,
  ) => () => void
  save: () => Promise<boolean>
  overwrite: () => Promise<boolean>
  /** Save the conflict's merge, keeping my value (`mine`) or theirs on the fields both changed. */
  resolve: (side: "mine" | "theirs") => Promise<boolean>
  dismissMerged: () => void
  reload: () => Promise<void>
  discard: () => Promise<boolean>
  validate: () => Promise<void>
  requestFocus: (nodeId: string, field?: readonly (string | number)[]) => void
  hasUnsavedChanges: () => boolean
  dismissError: () => void
}

function copyOf(draft: DraftWithEtag): WorkingCopy {
  return { spec: draft.draft.spec, layout: draft.draft.layout, scenarios: draft.draft.scenarios }
}

/**
 * The working copy of a loaded draft: as stored, with older layout menu labels moved into
 * the spec (`pages/draft/model/settings/menu-labels.ts`). A draft that had any shows unsaved
 * changes, so the next save (and so every publish) stores the labels where the menu reads them.
 */
function workingOf(draft: DraftWithEtag): WorkingCopy {
  const copy = copyOf(draft)

  return { ...copy, ...migrateMenuLabels({ spec: copy.spec, layout: copy.layout }) }
}

interface RefusedInput {
  result: Extract<ApiResult<unknown>, { ok: false }>
  action: Conflict["action"]
  merge?: (latest: DraftWithEtag) => MergeResult | null
}

/** The working session over the draft as `loaded`; one object while nothing in it changed. */
export function useDraftSession(graphId: string, loaded: DraftWithEtag): DraftSession {
  const api = useApi()
  const client = useQueryClient()
  const { derive, deriveNow } = useSpecDeriver()
  const [server, setServer] = useState(loaded)
  const [working, setWorking] = useState<WorkingCopy>(() => workingOf(loaded))
  const [problems, setProblems] = useState<string[]>([])
  const [loadKey, setLoadKey] = useState(0)
  const [busy, setBusy] = useState<DraftSession["busy"]>(null)
  const [conflict, setConflict] = useState<Conflict | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [validation, setValidation] = useState<ValidationRun | null>(null)
  const [focus, setFocus] = useState<DraftSession["focus"]>(null)
  const [merged, setMerged] = useState<MergedSave | null>(null)
  const flushRef = useRef<(() => (Partial<WorkingCopy> & { problems?: string[] }) | null) | null>(
    null,
  )
  const state = useRef({ server, working, problems })

  useEffect(() => {
    state.current = { server, working, problems }
  })

  const newerElsewhere =
    loaded.draft.revision > server.draft.revision ? loaded.draft.revision : null

  const adopt = useCallback(
    (draft: DraftWithEtag, replaceWorking: boolean) => {
      setServer(draft)
      client.setQueryData(queryKeys.draft(graphId), draft)

      if (replaceWorking) {
        setWorking(workingOf(draft))
        setProblems([])
        setLoadKey((k) => k + 1)
      }
    },
    [client, graphId],
  )

  const flushed = useCallback((): { copy: WorkingCopy; problems: string[] } => {
    const pending = flushRef.current?.() ?? null
    const { working: current, problems: known } = state.current

    if (!pending) return { copy: current, problems: known }

    const { problems: found, ...change } = pending
    const copy = { ...current, ...change }

    setWorking(copy)

    if (found) setProblems(found)

    return { copy, problems: found ?? known }
  }, [])

  const fetchLatest = useCallback(async (): Promise<DraftWithEtag | null> => {
    const latest = await api.getDraft(graphId)

    return latest.ok ? latest.data : null
  }, [api, graphId])

  /** A stale tag, failed precondition or vanished draft becomes a conflict; others an error. */
  const refused = useCallback(
    async ({ result, action, merge = () => null }: RefusedInput) => {
      const { error: failure } = result

      if (failure.status === 409 || failure.status === 404) {
        const latest = await fetchLatest()

        setConflict({ error: failure, latest, action, merge: latest ? merge(latest) : null })
      } else {
        setError(failure)
      }
    },
    [fetchLatest],
  )

  // Every PUT stores the derived spec (connectors, channels and the start derived from
  // the nodes); the working copy picks the derived spec up when nothing changed meanwhile.
  const put = useCallback(
    async (copy: WorkingCopy, etag: string) => {
      const spec = await deriveNow(copy.spec)
      const result = await api.saveDraft({
        graphId,
        etag,
        body: {
          spec,
          layout: copy.layout,
          scenarios: copy.scenarios,
        },
      })

      if (result.ok && spec !== copy.spec) {
        setWorking((current) => (current.spec === copy.spec ? { ...current, spec } : current))
      }

      return result
    },
    [api, graphId, deriveNow],
  )

  const saved = useCallback(
    (draft: DraftWithEtag) => {
      setConflict(null)
      adopt(draft, false)
      void client.invalidateQueries({ queryKey: queryKeys.graphs })
    },
    [adopt, client],
  )

  /**
   * Save `copy` over the revision `etag` names; the one PUT every save goes through. Refused
   * because the draft moved on, it merges with the latest draft: with no field changed
   * on both sides the merge is saved over the latest revision at once.
   */
  const store = useCallback(
    async (copy: WorkingCopy, etag: string): Promise<ApiResult<DraftWithEtag>> => {
      setBusy("saving")
      setError(null)
      setMerged(null)
      const base = copyOf(state.current.server)
      const result = await put(copy, etag)

      if (result.ok) {
        setBusy(null)
        saved(result.data)

        return result
      }

      if (result.error.status === 409) {
        const latest = await fetchLatest()
        const merge = latest ? mergeCopies({ base, mine: copy, theirs: copyOf(latest) }) : null

        if (latest && merge && merge.conflicts.length === 0) {
          const retried = await put(merge.mine, latest.etag)

          setBusy(null)

          if (retried.ok) {
            setWorking(copyOf(retried.data)) // the merge as stored (derived spec included)
            setLoadKey((k) => k + 1)
            saved(retried.data)
            setMerged({ revision: latest.draft.revision, by: latest.draft.updated_by })

            return retried
          }

          await refused({
            result: retried,
            action: "save",
            merge: (next) => mergeCopies({ base, mine: copy, theirs: copyOf(next) }),
          })

          return retried
        }

        setBusy(null)
        setConflict({ error: result.error, latest, action: "save", merge })

        return result
      }

      setBusy(null)
      await refused({ result, action: "save" })

      return result
    },
    [put, saved, fetchLatest, refused],
  )

  const saveWith = useCallback(
    async (etag: string): Promise<boolean> => {
      const { copy, problems: found } = flushed()

      if (found.length > 0) return false

      return (await store(copy, etag)).ok
    },
    [flushed, store],
  )

  const savePatch = useCallback(
    async (patch: DraftPatch, loadedBy: DraftWithEtag): Promise<DraftWithEtag> => {
      const { copy, problems: found } = flushed()

      if (found.length > 0) {
        throw new ApiError({
          status: 0,
          code: NOT_DECODABLE,
          detail: `fields that do not read: ${found.join("; ")}`,
        })
      }

      const patched = applyPatch({ working: copy, loaded: loadedBy.draft, patch })
      const next = patch.layout !== undefined ? { ...patched, layout: patch.layout } : patched

      setWorking(next)
      const result = await store(next, state.current.server.etag)

      if (!result.ok) throw result.error

      return result.data
    },
    [flushed, store],
  )

  const save = useCallback(() => saveWith(state.current.server.etag), [saveWith])

  const overwrite = useCallback(async () => {
    const latest = await fetchLatest()

    if (!latest) return false

    return saveWith(latest.etag)
  }, [fetchLatest, saveWith])

  const resolve = useCallback(
    async (side: "mine" | "theirs") => {
      const current = conflict

      if (!current?.latest || !current.merge) return false

      const copy = current.merge[side]

      setWorking(copy)
      setLoadKey((k) => k + 1)
      // The merge is against the latest revision: adopt it as the base the save goes over.
      setServer(current.latest)
      state.current = { ...state.current, server: current.latest, working: copy }

      return (await store(copy, current.latest.etag)).ok
    },
    [conflict, store],
  )

  const reload = useCallback(async () => {
    setBusy("reloading")
    const latest = await api.getDraft(graphId)

    setBusy(null)

    if (latest.ok) {
      setConflict(null)
      setValidation(null)
      adopt(latest.data, true)
    } else if (latest.error.isNotFound) {
      client.setQueryData(queryKeys.draft(graphId), null)
    } else {
      setError(latest.error)
    }
  }, [api, graphId, adopt, client])

  const discard = useCallback(async () => {
    setBusy("discarding")
    const result = await api.deleteDraft({ graphId, etag: state.current.server.etag })

    setBusy(null)

    if (result.ok) {
      setConflict(null)
      client.setQueryData(queryKeys.draft(graphId), null)
      void client.invalidateQueries({ queryKey: queryKeys.graphs })

      return true
    }

    await refused({ result, action: "discard" })

    return false
  }, [api, graphId, client, refused])

  const builderProblems = useCallback(
    async (spec: JsonObject) =>
      localProblems({
        spec,
        facts: await loadFlowFacts({ client, api, spec }),
        nameOf: (slot) => pathName({ path: `ctx.${slot}`, spec, types: [] }),
      }),
    [client, api],
  )

  const validate = useCallback(async () => {
    const { copy } = flushed()
    const current = state.current.server
    const unsaved = isDirty(copyOf(current), copy)

    setBusy("validating")
    const derived = unsaved ? await deriveNow(copy.spec) : copy.spec
    const result = unsaved ? await api.validateDocument(derived) : await api.validateDraft(graphId)
    // What the engine accepts but a test chat stops on.
    const extra = result.ok ? await builderProblems(derived) : []

    setBusy(null)

    if (result.ok) {
      // Findings about a message or rules table one card uses belong to that card;
      // the builder's own checks join the server's in the same list and counts.
      const diagnostics = anchorFindings([...result.data.diagnostics, ...extra], copy.spec)
      const valid = result.data.valid && !extra.some((d) => d.severity === "error")

      setValidation({
        result: { ...result.data, valid, diagnostics },
        of: unsaved ? "document" : "draft",
        revision: current.draft.revision,
      })
    } else {
      setError(result.error)
    }
  }, [api, graphId, flushed, deriveNow, builderProblems])

  const update = useCallback(
    (change: Partial<WorkingCopy>, found?: string[]) => {
      setWorking((current) => {
        const next = { ...current, ...change }

        if (change.spec) next.spec = derive(change.spec)

        return next
      })

      if (found) setProblems(found)
    },
    [derive],
  )

  const edit = useCallback(
    (patch: DraftPatch) => {
      setWorking((current) => {
        const next = { ...current }

        if (patch.spec !== undefined) next.spec = derive(patch.spec)

        if (patch.scenarios !== undefined) next.scenarios = patch.scenarios

        if (patch.layout !== undefined) next.layout = patch.layout

        return next
      })
    },
    [derive],
  )

  const registerFlush = useCallback((flush: NonNullable<typeof flushRef.current>) => {
    flushRef.current = flush

    return () => {
      if (flushRef.current === flush) flushRef.current = null
    }
  }, [])

  /** Dirty right now, edits still inside the canvas's change debounce included. */
  const hasUnsavedChanges = useCallback((): boolean => {
    const { copy } = flushed()

    return isDirty(copyOf(state.current.server), copy)
  }, [flushed])

  const requestFocus = useCallback(
    (nodeId: string, field?: readonly (string | number)[]) =>
      setFocus((f) => {
        const seq = (f?.seq ?? 0) + 1

        return field ? { nodeId, field, seq } : { nodeId, seq }
      }),
    [],
  )
  const dismissError = useCallback(() => setError(null), [])
  const dismissMerged = useCallback(() => setMerged(null), [])
  const dirty = useMemo(() => isDirty(copyOf(server), working), [server, working])

  // One object while nothing in it changed: the draft layout passes it down as context.
  return useMemo(
    () => ({
      graphId,
      server,
      working,
      dirty,
      loadKey,
      busy,
      problems,
      conflict,
      error,
      validation,
      newerElsewhere,
      focus,
      merged,
      update,
      edit,
      registerFlush,
      save,
      savePatch,
      overwrite,
      resolve,
      dismissMerged,
      reload,
      discard,
      validate,
      requestFocus,
      hasUnsavedChanges,
      dismissError,
    }),
    [
      graphId,
      server,
      working,
      dirty,
      loadKey,
      busy,
      problems,
      conflict,
      error,
      validation,
      newerElsewhere,
      focus,
      merged,
      update,
      edit,
      registerFlush,
      save,
      savePatch,
      overwrite,
      resolve,
      dismissMerged,
      reload,
      discard,
      validate,
      requestFocus,
      hasUnsavedChanges,
      dismissError,
    ],
  )
}
