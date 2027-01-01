/**
 * The specs of every version the Live page needs, loaded with the builder API; the set grows as
 * subgraph pins come in (`specsToLoad`).
 */
import { useQueries } from "@tanstack/react-query"
import { useState } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { versionQuery } from "@/shared/api/builder/queries"
import type { JsonObject } from "@/shared/lib/json"

import { specsToLoad, type SpecsByRef } from "./derive"

/** The refs of a set of specs, sorted: `A@1` may be replaced by `A@2` after an activation. */
function refsOf(specs: SpecsByRef): string {
  return [...specs.keys()].toSorted().join("|")
}

export function useLiveSpecs(graphs: readonly GraphOverview[]) {
  const api = useApi()
  const [specs, setSpecs] = useState<SpecsByRef>(new Map())
  const refs = specsToLoad(graphs, specs)
  const results = useQueries({
    queries: refs.map((ref) => {
      const at = ref.lastIndexOf("@")
      const graphId = ref.slice(0, at)
      const version = Number(ref.slice(at + 1))

      const { queryKey, queryFn } = versionQuery({ api, graphId, version })

      return { queryKey, queryFn, staleTime: Infinity } // published versions are immutable
    }),
  })
  const loaded = new Map<string, JsonObject>()

  for (const [i, r] of results.entries()) {
    const ref = refs[i]

    if (ref && r.data) loaded.set(ref, r.data.spec)
  }

  if (refsOf(loaded) !== refsOf(specs)) setSpecs(loaded)

  const error = results.find((r) => r.isError)?.error ?? null

  // The state, not `loaded`: it keeps its identity between renders, so the page's memos hold.
  return { specs, pending: results.some((r) => r.isPending), error }
}
