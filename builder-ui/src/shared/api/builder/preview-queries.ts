/**
 * The preview queries more than one slice reads: the engine's preview options and one preview
 * session. Each caller adds its own `staleTime`, `retry` or `enabled`.
 */
import { queryOptions } from "@tanstack/react-query"

import type { BuilderApi } from "./client"
import { unwrap } from "./http"
import { previewKeys, SESSION_REFRESH_MS } from "./preview-keys"

/** What `/previews/options` says the engine offers (channels, fixtures, customers). */
export function previewOptionsQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: previewKeys.options,
    queryFn: () => unwrap(api.previewOptions()),
  })
}

/** One preview session, read again every `SESSION_REFRESH_MS` until a read fails (it is gone). */
export function previewSessionQuery(api: BuilderApi, previewId: string) {
  return queryOptions({
    queryKey: previewKeys.session(previewId),
    queryFn: () => unwrap(api.getPreview(previewId)),
    refetchInterval: (query) => (query.state.error ? false : SESSION_REFRESH_MS),
  })
}
