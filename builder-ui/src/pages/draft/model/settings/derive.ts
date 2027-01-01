/**
 * What the draft session works out for the author on every edit and before every save or
 * validation: `graph.connectors` from the tools and types the graph uses
 * (`entities/flow/model/connectors.ts`), so V007 never fires for a tool the author picked; and, for
 * a reusable part, its interface from its cards (`pages/draft/model/graph/part-interface.ts`). The
 * catalog parts are the editors' cached queries (`/catalog/tools`, `/catalog/types`); until they
 * load, edits pass through unchanged and a save waits for them.
 */
import { useQueryClient } from "@tanstack/react-query"
import { useCallback, useMemo } from "react"

import { withDerivedConnectors, type ConnectorCatalog } from "@/entities/flow"
import { withDerivedInterface } from "@/pages/draft/model/graph/part-interface"
import { useApi } from "@/shared/api/builder/api-context"
import { queryKeys, toolsQuery, typesQuery } from "@/shared/api/builder/queries"
import type { JsonObject } from "@/shared/lib/json"

/** The two ways the draft session derives `graph.connectors` and a part's interface. */
export interface SpecDeriver {
  /** With the catalog as cached now (unchanged while it is still loading). */
  derive: (spec: JsonObject) => JsonObject
  /** With the catalog, loading it first if needed (unchanged if it cannot be loaded). */
  deriveNow: (spec: JsonObject) => Promise<JsonObject>
}

/** The deriver for this console's catalog cache; both functions keep their identity. */
export function useSpecDeriver(): SpecDeriver {
  const api = useApi()
  const client = useQueryClient()

  const cached = useCallback((): ConnectorCatalog | null => {
    const tools = client.getQueryData<ConnectorCatalog["tools"]>(queryKeys.catalogPart("tools"))
    const types = client.getQueryData<ConnectorCatalog["types"]>(queryKeys.catalogPart("types"))

    return tools && types ? { tools, types } : null
  }, [client])

  const derive = useCallback(
    (spec: JsonObject) => {
      const catalog = cached()

      return withDerivedInterface(catalog ? withDerivedConnectors(spec, catalog) : spec)
    },
    [cached],
  )

  const deriveNow = useCallback(
    async (spec: JsonObject) => {
      try {
        const forever = { staleTime: Infinity } as const
        const [tools, types] = await Promise.all([
          client.fetchQuery({ ...toolsQuery(api), ...forever }),
          client.fetchQuery(typesQuery(api)),
        ])

        return withDerivedInterface(withDerivedConnectors(spec, { tools, types }))
      } catch {
        return withDerivedInterface(spec)
      }
    },
    [api, client],
  )

  return useMemo(() => ({ derive, deriveNow }), [derive, deriveNow])
}
