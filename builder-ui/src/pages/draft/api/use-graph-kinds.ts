/** The graph kinds the engine knows, for the new-graph and import pickers. */
import { useQuery } from "@tanstack/react-query"

import { useApi } from "@/shared/api/builder/api-context"
import type { GraphKind } from "@/shared/api/builder/dto"
import { enumsQuery } from "@/shared/api/builder/queries"

/** A kind the editor can start: a root graph or a subgraph. */
export function isGraphKind(value: string): value is GraphKind {
  return value === "ROOT" || value === "SUBGRAPH"
}

/** The kinds the editor can start, from the catalog (`GET /catalog/enums`); empty while loading. */
export function useGraphKinds(): GraphKind[] {
  const api = useApi()
  const enums = useQuery(enumsQuery(api))

  return (enums.data?.graph_kinds ?? []).filter(isGraphKind)
}
