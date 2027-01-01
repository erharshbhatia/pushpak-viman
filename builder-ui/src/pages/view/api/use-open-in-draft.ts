/**
 * "Add a test" / "Edit this test" on a published version: a version never changes, so tests are
 * added and changed in the workflow's draft. Opens the draft's Tests tab (on `testId` when given),
 * starting the draft from this version first when the workflow has none. Whether there is one
 * is read from the engine at the click, not from the page's cache: a draft deleted or started
 * elsewhere since the page loaded must not send the user to an empty draft page.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "react-router-dom"

import { useApi } from "@/shared/api/builder/api-context"
import type { GraphKind } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"
import { draftTestPath, routes } from "@/shared/config/routes"

interface OpenInDraftInput {
  graphId: string
  kind: GraphKind
  version: number
}

export function useOpenInDraft({ graphId, kind, version }: OpenInDraftInput) {
  const api = useApi()
  const client = useQueryClient()
  const navigate = useNavigate()

  return useMutation({
    mutationFn: async (_testId: string | null) => {
      if ((await api.getDraft(graphId)).ok) return

      try {
        await unwrap(api.createDraft({ graphId, kind, fromVersion: version }))
      } catch (error) {
        // Started elsewhere between the two calls: open that draft rather than fail.
        const existing = await api.getDraft(graphId)

        if (!existing.ok) throw error
      }

      await Promise.all([
        client.invalidateQueries({ queryKey: queryKeys.drafts }),
        client.invalidateQueries({ queryKey: queryKeys.draft(graphId) }),
        client.invalidateQueries({ queryKey: queryKeys.graphs }),
      ])
    },
    onSuccess: (_done, testId) => {
      void navigate(
        testId ? draftTestPath({ graphId, testId }) : routes.draft(graphId, "scenarios"),
      )
    },
  })
}
