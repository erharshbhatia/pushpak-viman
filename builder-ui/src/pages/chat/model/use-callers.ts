/** The stored root versions that pin a subgraph, for a subgraph test chat's "Run via a caller". */
import { useQueries } from "@tanstack/react-query"

import { useApi } from "@/shared/api/builder/api-context"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { versionQuery } from "@/shared/api/builder/queries"

import { callersPinning, type StoredVersion } from "./graph-links"

/** Stored root versions that pin `ref` (null while loading, or when there is no ref to pin). */
export function useCallers(ref: string | null, graphs: readonly GraphOverview[]): string[] | null {
  const api = useApi()
  const roots = ref
    ? graphs.flatMap((g) =>
        g.kind === "ROOT"
          ? g.versions.map((v) => ({ graphId: g.graph_id, version: v.version }))
          : [],
      )
    : []
  const loaded = useQueries({
    queries: roots.map(({ graphId, version }) => {
      const { queryKey, queryFn } = versionQuery({ api, graphId, version })

      return { queryKey, queryFn, staleTime: Infinity }
    }),
  })

  if (!ref) return null

  if (loaded.some((q) => q.isPending)) return null

  const stored: StoredVersion[] = loaded.flatMap((q) =>
    q.data ? [{ graphId: q.data.graph_id, version: q.data.version, spec: q.data.spec }] : [],
  )

  return callersPinning(stored, ref)
}
