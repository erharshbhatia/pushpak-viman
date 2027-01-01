/**
 * The lifecycle calls (§7): publish a draft (optionally activating it), move the
 * active pointer (activate / roll back), read a version's usage, retire a version, and read
 * the audit trail. Every success refreshes the graph list, the audit trail and the catalog
 * (published subgraphs change what callers may pin).
 */
import {
  infiniteQueryOptions,
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query"

import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi, PublishOptions } from "@/shared/api/builder/client"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"

import { noteToSend } from "../model/notes"

const EVENTS_PAGE = 25
/** The first audit page has no cursor; later pages take the API's string one. */
const FIRST_PAGE: string | null = null

function useRefreshGraph(graphId: string) {
  const client = useQueryClient()

  return () => {
    void client.invalidateQueries({ queryKey: queryKeys.graphs })
    void client.invalidateQueries({ queryKey: queryKeys.events(graphId) })
    void client.invalidateQueries({ queryKey: queryKeys.versions(graphId) })
    void client.invalidateQueries({ queryKey: queryKeys.catalog })
  }
}

/** A publish with its change note ("what changed"). */
export type GoLiveOptions = PublishOptions

/**
 * Publish deletes the draft on the server. The draft query is left as it is so the Publish
 * tab can show the result; `forgetDraft` drops it when the author moves on.
 *
 * The change note is sent as `note` and stored with the version (`notes.ts`).
 */
export function usePublish(graphId: string) {
  const api = useApi()
  const refresh = useRefreshGraph(graphId)

  return useMutation({
    mutationFn: ({ note, ...options }: GoLiveOptions) => {
      const sent = noteToSend(note)

      return unwrap(api.publish(graphId, sent ? { ...options, note: sent } : options))
    },
    onSuccess: refresh,
  })
}

export function useActivate(graphId: string) {
  const api = useApi()
  const refresh = useRefreshGraph(graphId)

  return useMutation({
    mutationFn: (version: number) => unwrap(api.activate(graphId, version)),
    onSuccess: refresh,
  })
}

export function useRetire(graphId: string) {
  const api = useApi()
  const refresh = useRefreshGraph(graphId)

  return useMutation({
    mutationFn: (version: number) => unwrap(api.retire(graphId, version)),
    onSuccess: refresh,
  })
}

/** A graph's audit trail pages, newest first; a lifecycle call invalidates them via `events`. */
function auditTrailQuery(api: BuilderApi, graphId: string) {
  return infiniteQueryOptions({
    queryKey: queryKeys.eventPages(graphId),
    queryFn: ({ pageParam }) =>
      unwrap(api.events(graphId, { limit: EVENTS_PAGE, cursor: pageParam })),
    initialPageParam: FIRST_PAGE,
    getNextPageParam: (last) => last.next_cursor,
  })
}

/** The audit trail, newest first, a page at a time. */
export function useAuditTrail(graphId: string) {
  const api = useApi()

  return useInfiniteQuery(auditTrailQuery(api, graphId))
}
