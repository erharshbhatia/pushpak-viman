/**
 * The catalog the canvas draws with: node types, one form per type (from its JSON Schema),
 * and the published subgraphs. Loaded once per session (the engine release fixes the node
 * types; subgraphs change only on publish, which invalidates `queryKeys.catalog`).
 */
import { queryOptions, useQuery } from "@tanstack/react-query"

import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"

import type { BuilderCatalog } from "../model/catalog"
import { nodeForm, type NodeForm } from "../model/schema-form"

/** Fetches the node types, their forms and the published subgraphs as one catalog. */
async function loadCatalog(api: BuilderApi): Promise<BuilderCatalog> {
  const [nodeTypes, subgraphs] = await Promise.all([
    unwrap(api.nodeTypes()),
    unwrap(api.subgraphs()),
  ])
  const forms: Record<string, NodeForm> = {}

  await Promise.all(
    nodeTypes.map(async (info) => {
      forms[info.type] = nodeForm(await unwrap(api.nodeTypeSchema(info.type)))
    }),
  )

  return { nodeTypes, forms, subgraphs }
}

/** The builder catalog, kept for the session (a publish invalidates `queryKeys.catalog`). */
function catalogQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalog,
    queryFn: () => loadCatalog(api),
    staleTime: Infinity,
  })
}

/** The builder catalog as a query, loaded once per session. */
export function useCatalog() {
  const api = useApi()

  return useQuery(catalogQuery(api))
}
