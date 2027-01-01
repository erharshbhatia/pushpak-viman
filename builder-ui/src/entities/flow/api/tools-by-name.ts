/** The tool catalog by name (titles, business-reason labels), shared with the editors' cached query. */
import { useQuery } from "@tanstack/react-query"
import { useMemo } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import type { ToolOut } from "@/shared/api/builder/dto"
import { toolsQuery } from "@/shared/api/builder/queries"

/** The tool catalog by tool name, cached for the session. */
export function useToolsByName(): ReadonlyMap<string, ToolOut> {
  const api = useApi()
  const tools = useQuery({ ...toolsQuery(api), staleTime: Infinity })

  return useMemo(() => new Map((tools.data ?? []).map((t) => [t.name, t])), [tools.data])
}
