/** The Connections page's server state: the installed connectors (`GET /connections`). */
import { queryOptions } from "@tanstack/react-query"

import type { BuilderApi } from "@/shared/api/builder/client"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"

/** The installed connectors; deployment config, so it changes only on a restart. */
export function connectionsQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.connections,
    queryFn: () => unwrap(api.connections()),
  })
}
