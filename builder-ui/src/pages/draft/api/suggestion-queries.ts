import { useMutation, useQueryClient } from "@tanstack/react-query"

import { useDraftSaveSeam } from "@/pages/draft/model/draft-session"
import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { DraftWithEtag, GenerateRequest } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"

interface AcceptSuggestedTestInput {
  api: Pick<BuilderApi, "acceptSuggestion">
  id: string
  etag: string
}

/** Accept a suggested test into the draft (`If-Match`); throws the API error. */
export async function acceptSuggestedTest({
  api,
  id,
  etag,
}: AcceptSuggestedTestInput): Promise<DraftWithEtag> {
  const result = await api.acceptSuggestion({ suggestionId: id, draftEtag: etag })

  if (!result.ok) throw result.error

  return result.data
}

/** Generate, accept and dismiss suggested tests, refreshing what each one changes. */
export function useSuggestionMutations(graphId: string, draft: DraftWithEtag) {
  const api = useApi()
  const client = useQueryClient()
  const seam = useDraftSaveSeam(graphId)
  const invalidate = () => {
    void client.invalidateQueries({ queryKey: queryKeys.suggestions(graphId) })
    void client.invalidateQueries({ queryKey: queryKeys.coverage(graphId) })
    void client.invalidateQueries({ queryKey: queryKeys.pathsOf(graphId) })
  }
  const generate = useMutation({
    mutationFn: (body: GenerateRequest) => unwrap(api.generateSuggestions(graphId, body)),
    onSuccess: () => {
      invalidate()
      void client.invalidateQueries({ queryKey: queryKeys.fixtures })
    },
  })
  const accept = useMutation({
    mutationFn: (id: string) => acceptSuggestedTest({ api, id, etag: draft.etag }),
    onSuccess: async (saved) => {
      await client.cancelQueries({ queryKey: queryKeys.draft(graphId) })
      client.setQueryData(queryKeys.draft(graphId), saved)

      if (seam) await seam.reload()

      void client.invalidateQueries({ queryKey: queryKeys.graphs })
      invalidate()
    },
  })
  const dismiss = useMutation({
    mutationFn: (id: string) => unwrap(api.dismissSuggestion(id)),
    onSuccess: invalidate,
  })

  return { generate, accept, dismiss }
}
