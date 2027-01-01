/** What a test chat's setup runs: the stored version, or the draft, with the ref callers pin. */
import { useQuery } from "@tanstack/react-query"

import { useApi } from "@/shared/api/builder/api-context"
import type { GraphKind } from "@/shared/api/builder/dto"
import { draftQuery, versionQuery } from "@/shared/api/builder/queries"
import type { JsonObject } from "@/shared/lib/json"

import type { PreviewChatTarget } from "./preview-target"

/** The version or draft, loaded: its document and what the setup needs to know about it. */
export interface ReadySubject {
  state: "ready"
  kind: GraphKind
  spec: JsonObject
  /** The draft's saved revision (drafts only). */
  revision: number | null
  /** The ref callers pin for this target: the version, or the version a draft stands in for. */
  pinnedRef: string | null
  retired: boolean
}

/** The setup's subject: ready, loading, failed, or a draft target with no draft. */
export type SetupSubject =
  | ReadySubject
  | { state: "loading" }
  | { state: "error"; error: unknown }
  | { state: "no-draft" }

/** Loads the version or the draft a test chat's setup runs. */
export function useSetupSubject(target: PreviewChatTarget): SetupSubject {
  const api = useApi()
  // The same keys and shapes as the version viewer and the draft editor, so the cache is shared.
  const versionNumber = target.kind === "version" ? target.version : 0
  const version = useQuery({
    ...versionQuery({ api, graphId: target.graphId, version: versionNumber }),
    staleTime: Infinity,
    enabled: target.kind === "version",
  })
  const draft = useQuery({
    ...draftQuery(api, target.graphId),
    enabled: target.kind === "draft",
  })

  if (target.kind === "version") {
    if (version.isError) return { state: "error", error: version.error }

    if (version.isPending) return { state: "loading" }

    const v = version.data

    return {
      state: "ready",
      kind: v.kind,
      spec: v.spec,
      revision: null,
      pinnedRef: `${v.graph_id}@${v.version}`,
      retired: v.status === "RETIRED",
    }
  }

  if (draft.isError) return { state: "error", error: draft.error }

  if (draft.isPending) return { state: "loading" }

  if (draft.data === null) return { state: "no-draft" }

  const d = draft.data.draft

  return {
    state: "ready",
    kind: d.kind,
    spec: d.spec,
    revision: d.revision,
    pinnedRef: d.base_version !== null ? `${d.graph_id}@${d.base_version}` : null,
    retired: false,
  }
}
