/**
 * What the ready-made flows a document uses give back, per outcome:
 * the published document of every flow saved whole (`SUBGRAPH` `save_as: ctx`) is read once
 * (published versions never change, INVARIANTS 14) and turned into `FlowFacts` for the
 * path-aware data flow (`entities/flow/model/slot-flow.ts`). Outside a query client or API provider
 * (unit renders) only the flows catalog's declared outputs are known.
 */
import { QueryClientContext, type QueryClient } from "@tanstack/react-query"
import { useContext, useEffect, useMemo, useState } from "react"

import { flowFacts, flowRefsOf, type FlowFacts } from "@/entities/flow"
import { useOptionalApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { GraphVersion } from "@/shared/api/builder/dto"
import { queryKeys, versionQuery } from "@/shared/api/builder/queries"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

const REF = /^([a-z][a-z0-9_]*)@([1-9][0-9]*)$/

/** The facts for `spec`'s flows, from `subgraphs` (the catalog) and the documents loaded so far. */
export function useFlowFacts(
  spec: JsonObject,
  subgraphs: readonly { ref: string; outputs: readonly { name: string }[] }[],
): FlowFacts {
  const client = useContext(QueryClientContext)
  const api = useOptionalApi()
  const refs = flowRefsOf(spec)
  const key = refs.join(",")
  // Documents fetched after the first render; the cache holds the ones already read.
  const [arrived, setArrived] = useState<ReadonlyMap<string, JsonObject>>(() => new Map())

  useEffect(() => {
    if (!client || !api) return undefined

    let live = true

    for (const ref of key ? key.split(",") : []) {
      const match = REF.exec(ref)

      if (!match) continue

      const query = versionQuery({
        api,
        graphId: defined(match[1], "match[1]"),
        version: Number(match[2]),
      })

      if (client.getQueryData(query.queryKey)) continue

      client.fetchQuery({ ...query, staleTime: Infinity }).then(
        (version) => live && setArrived((prev) => new Map(prev).set(ref, version.spec)),
        () => undefined,
      )
    }

    return () => {
      live = false
    }
  }, [client, api, key])

  return useMemo(() => {
    const documents = new Map<string, JsonObject>()

    for (const ref of key ? key.split(",") : []) {
      const match = REF.exec(ref)

      if (!match || !client) continue

      const document =
        arrived.get(ref) ??
        client.getQueryData<GraphVersion>(
          queryKeys.version(defined(match[1], "match[1]"), Number(match[2])),
        )?.spec

      if (document) documents.set(ref, document)
    }

    return flowFacts(subgraphs, documents)
  }, [client, key, subgraphs, arrived])
}

interface LoadFlowFactsInput {
  client: QueryClient
  api: BuilderApi
  spec: JsonObject
  subgraphs?: readonly { ref: string; outputs: readonly { name: string }[] }[]
}

/**
 * The facts for `spec`'s flows once every flow document is loaded (for checks that must not
 * guess, such as validation's "nothing fills this detail"); null when one could not be read.
 */
export async function loadFlowFacts({
  client,
  api,
  spec,
  subgraphs = [],
}: LoadFlowFactsInput): Promise<FlowFacts | null> {
  const documents = new Map<string, JsonObject>()

  for (const ref of flowRefsOf(spec)) {
    const match = REF.exec(ref)

    if (!match) return null

    try {
      const version = await client.fetchQuery({
        ...versionQuery({ api, graphId: defined(match[1], "match[1]"), version: Number(match[2]) }),
        staleTime: Infinity,
      })

      documents.set(ref, version.spec)
    } catch {
      return null
    }
  }

  return flowFacts(subgraphs, documents)
}
