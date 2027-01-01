/**
 * The open draft as server state, and the calls that start one. A graph without a
 * draft is `null`, not an error. Saving, discarding and validating an open draft live in the
 * draft session (`session.ts`), which owns the working copy.
 */
import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { startFromNode, type NewGraphStart } from "@/features/start-workflow"
import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { GraphKind } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { draftQuery, queryKeys } from "@/shared/api/builder/queries"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

/** The draft of `graphId` as server state (`null` when the graph has none). */
export function useDraft(graphId: string) {
  const api = useApi()

  return useQuery(draftQuery(api, graphId))
}

interface ValidationQueryInput {
  api: BuilderApi
  graphId: string
  revision: number
}

/** The server's validation of the saved draft, keyed by the revision it judged. */
export function validationQuery({ api, graphId, revision }: ValidationQueryInput) {
  return queryOptions({
    queryKey: queryKeys.validation(graphId, revision),
    queryFn: () => unwrap(api.validateDraft(graphId)),
  })
}

/** What `useCreateDraft` needs to start a draft. */
export interface CreateDraft {
  graphId: string
  kind: GraphKind
  /** A stored version of the same graph id (any status), or null for a new skeleton. */
  fromVersion: number | null
  /** For a new skeleton: keep it, or replace its nodes with one first node (saved at once). */
  start?: NewGraphStart
}

/**
 * `POST /drafts`: a skeleton (new graph id) or a copy of any stored version. A skeleton started
 * from a first node is saved over at once (`PUT`, revision 2), like an import.
 */
export function useCreateDraft() {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: async ({ graphId, kind, fromVersion, start }: CreateDraft) => {
      const created = await unwrap(api.createDraft({ graphId, kind, fromVersion }))

      if (fromVersion !== null || start?.kind !== "node") return created

      const spec = startFromNode({
        skeleton: created.draft.spec,
        nodeId: start.nodeId,
        type: start.type,
      })

      return unwrap(api.saveDraft({ graphId, etag: created.etag, body: { spec, layout: null } }))
    },
    onSuccess: (created) => {
      client.setQueryData(queryKeys.draft(created.draft.graph_id), created)
      void client.invalidateQueries({ queryKey: queryKeys.graphs })
    },
  })
}

/** What `useImportDraft` needs to import a document as a draft. */
export interface ImportDraft {
  graphId: string
  kind: GraphKind
  /** An imported document, already validated with `POST /validate`. */
  document: JsonObject
  /** Its tests (from the document, or a `tests.yaml` given with it). */
  scenarios?: JsonValue[]
}

/** Import: create the draft (a skeleton), then save the imported document over it. */
export function useImportDraft() {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: async ({ graphId, kind, document, scenarios = [] }: ImportDraft) => {
      const created = await unwrap(api.createDraft({ graphId, kind, fromVersion: null }))

      return unwrap(
        api.saveDraft({
          graphId,
          etag: created.etag,
          body: { spec: document, layout: null, scenarios },
        }),
      )
    },
    onSuccess: (saved) => {
      client.setQueryData(queryKeys.draft(saved.draft.graph_id), saved)
      void client.invalidateQueries({ queryKey: queryKeys.graphs })
    },
  })
}

/** `POST /validate` for a document that is not a draft yet (import). */
export function useValidateDocument() {
  const api = useApi()

  return useMutation({
    mutationFn: (document: JsonObject) => unwrap(api.validateDocument(document)),
  })
}
