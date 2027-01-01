/** The preview options (test customers, fixtures, event sources) a test chat and its tests offer. */
import { useQuery } from "@tanstack/react-query"

import { useApi } from "@/shared/api/builder/api-context"
import { previewOptionsQuery } from "@/shared/api/builder/preview-queries"

/** The engine's preview options, cached for a minute. */
export function usePreviewOptions() {
  const api = useApi()

  return useQuery({ ...previewOptionsQuery(api), staleTime: 60_000 })
}
