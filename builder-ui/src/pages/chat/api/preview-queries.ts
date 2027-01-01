/**
 * Preview sessions as server state. Sessions live in engine-api memory: a 404 means the
 * preview ended, expired or the engine restarted, so a session query stops refreshing then.
 */
import {
  infiniteQueryOptions,
  queryOptions,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useCallback } from "react"

import { type GraphRefLink, subgraphUses } from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { PreviewCreate, PreviewSession, PreviewTraversal } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import { unwrap } from "@/shared/api/builder/http"
import { previewKeys } from "@/shared/api/builder/preview-keys"
import { previewSessionQuery } from "@/shared/api/builder/preview-queries"
import { draftQuery, versionQuery } from "@/shared/api/builder/queries"
import type { JsonObject } from "@/shared/lib/json"

import { nodeHome, type StoredVersion } from "../model/graph-links"
import { type PreviewChatTarget } from "../model/preview-target"
import { HISTORY_PAGE } from "../model/transcripts"

/** The first history page has no cursor; later pages take the API's string one. */
const FIRST_PAGE: string | null = null

/** This engine's open previews; starting or ending one invalidates the list. */
function previewListQuery(api: BuilderApi) {
  return queryOptions({ queryKey: previewKeys.list, queryFn: () => unwrap(api.listPreviews()) })
}

interface PreviewTraversalQueryInput {
  api: BuilderApi
  previewId: string
  traversalId: string
}

/** One traversal's report in a preview world, always read again. */
function previewTraversalQuery({ api, previewId, traversalId }: PreviewTraversalQueryInput) {
  return queryOptions({
    queryKey: previewKeys.traversal({ previewId, traversalId }),
    queryFn: (): Promise<PreviewTraversal> =>
      unwrap(api.previewTraversal({ previewId, traversalId })),
    staleTime: 0,
  })
}

interface ChatTraversalQueryInput {
  api: BuilderApi
  previewId: string
  traversalId: string
  seen: number
}

/** The report of the traversal a chat is in, as it stood when the feed had `seen` messages. */
function chatTraversalQuery({ api, previewId, traversalId, seen }: ChatTraversalQueryInput) {
  return queryOptions({
    queryKey: [...previewKeys.traversal({ previewId, traversalId }), "seen", seen],
    queryFn: (): Promise<PreviewTraversal> =>
      unwrap(api.previewTraversal({ previewId, traversalId })),
    staleTime: Infinity,
  })
}

/** Saved test chats, newest first, a page at a time; ending a chat invalidates them. */
export function testChatHistoryQuery(api: BuilderApi) {
  return infiniteQueryOptions({
    queryKey: previewKeys.history,
    queryFn: ({ pageParam }) => unwrap(api.testChatHistory(pageParam, HISTORY_PAGE)),
    initialPageParam: FIRST_PAGE,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
}

/** One saved test chat's transcript; a saved chat never changes. */
export function savedTestChatQuery(api: BuilderApi, previewId: string) {
  return queryOptions({
    queryKey: previewKeys.saved(previewId),
    queryFn: () => unwrap(api.savedTestChat(previewId)),
    staleTime: Infinity, // a saved chat never changes
  })
}

/** This engine's open previews (to resume one after the page was closed). */
export function usePreviewList() {
  const api = useApi()

  return useQuery(previewListQuery(api))
}

/** One preview session, refreshed until it is gone. */
export function usePreviewSession(previewId: string) {
  const api = useApi()

  return useQuery(previewSessionQuery(api, previewId))
}

/** Keep the session query in step with the session a turn answered with. */
export function useSessionWriter(): (session: PreviewSession) => void {
  const client = useQueryClient()

  return useCallback(
    (session: PreviewSession) =>
      client.setQueryData(previewKeys.session(session.preview_id), session),
    [client],
  )
}

/** Starts a preview and caches its session. */
export function useCreatePreview() {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: (request: PreviewCreate) => unwrap(api.createPreview(request)),
    onSuccess: (started) => {
      client.setQueryData(previewKeys.session(started.preview_id), started.session)
      void client.invalidateQueries({ queryKey: previewKeys.list })
    },
  })
}

/** Ends a preview (one already gone counts as ended). */
export function useEndPreview() {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: async (previewId: string) => {
      const result = await api.endPreview(previewId)

      // Already gone (expired, restarted): ending it is done.
      if (!result.ok && result.error.isNotFound)
        return { preview_id: previewId, ended: true as const }

      return unwrap(Promise.resolve(result))
    },
    onSuccess: (ended) => {
      client.removeQueries({ queryKey: previewKeys.session(ended.preview_id) })
      void client.invalidateQueries({ queryKey: previewKeys.list })
      void client.invalidateQueries({ queryKey: previewKeys.history })
    },
  })
}

/** The open test chat used longest ago (`except`: one to keep), or null. Pure. */
export function oldestPreview(
  sessions: readonly PreviewSession[],
  except: string | null = null,
): PreviewSession | null {
  let oldest: PreviewSession | null = null

  for (const s of sessions) {
    if (s.preview_id === except) continue

    if (oldest === null || s.last_used_at < oldest.last_used_at) oldest = s
  }

  return oldest
}

/**
 * "Close the oldest test chat": when the server's limit of open
 * test chats is reached, end the one used longest ago, so a new chat (or a replay) can start.
 */
export function useCloseOldestPreview() {
  const api = useApi()
  const client = useQueryClient()

  return useCallback(
    async (except: string | null = null): Promise<boolean> => {
      const list = await api.listPreviews()

      if (!list.ok) return false

      const oldest = oldestPreview(list.data.items, except)

      if (!oldest) return false

      await api.endPreview(oldest.preview_id)
      client.removeQueries({ queryKey: previewKeys.session(oldest.preview_id) })
      void client.invalidateQueries({ queryKey: previewKeys.list })
      void client.invalidateQueries({ queryKey: previewKeys.history })

      return true
    },
    [api, client],
  )
}

interface UsePreviewTraversalInput {
  previewId: string
  traversalId: string
}

/** One traversal's report in a preview world (read again each time the drawer opens). */
export function usePreviewTraversal({ previewId, traversalId }: UsePreviewTraversalInput) {
  const api = useApi()

  return useQuery(previewTraversalQuery({ api, previewId, traversalId }))
}

interface UseChatTraversalInput {
  previewId: string
  traversalId: string | null
  seen: number
}

/**
 * The report of the traversal a chat is in now, read again whenever the feed grows (`seen`, the
 * number of messages): the chat's plain status, the failure row and "Save as test" read it.
 */
export function useChatTraversal({ previewId, traversalId, seen }: UseChatTraversalInput) {
  const api = useApi()

  return useQuery({
    ...chatTraversalQuery({ api, previewId, traversalId: traversalId ?? "", seen }),
    enabled: traversalId !== null,
    placeholderData: (previous) => previous,
  })
}

/** The spec a preview target runs: the version's, or the draft's as stored (null while loading). */
export function useTargetSpec(target: PreviewChatTarget): JsonObject | null {
  const api = useApi()
  const versionNumber = target.kind === "version" ? target.version : 0
  const version = useQuery({
    ...versionQuery({ api, graphId: target.graphId, version: versionNumber }),
    staleTime: Infinity,
    enabled: target.kind === "version",
  })
  const draft = useQuery({
    ...draftQuery(api, target.graphId),
    enabled: target.kind === "draft",
  })

  return target.kind === "version" ? (version.data?.spec ?? null) : (draft.data?.draft.spec ?? null)
}

/** Whether a session query failed because the preview is gone (ended, expired, engine restarted). */
export function isGone(error: Error | null): boolean {
  return isApiError(error) && error.isNotFound
}

/**
 * Where a trace row's node lives: the graph `link` names, or a subgraph version it pins that
 * holds the node (null while loading). Same query keys as the viewer and editor (shared cache).
 */
export function useNodeHome(link: GraphRefLink | null, nodeId: string | null): GraphRefLink | null {
  const api = useApi()
  const isVersion = link?.kind === "version"
  const graphId = link?.graphId ?? ""
  const versionNumber = link?.kind === "version" ? link.version : 0
  const version = useQuery({
    ...versionQuery({ api, graphId, version: versionNumber }),
    staleTime: Infinity,
    enabled: Boolean(link && nodeId && isVersion),
  })
  const draft = useQuery({
    ...draftQuery(api, graphId),
    enabled: Boolean(link && nodeId && !isVersion),
  })
  const spec: JsonObject | null = isVersion
    ? (version.data?.spec ?? null)
    : (draft.data?.draft.spec ?? null)
  const uses = spec && nodeId ? subgraphUses(spec) : []
  const pinned = useQueries({
    queries: uses.map((use) => {
      const { queryKey, queryFn } = versionQuery({
        api,
        graphId: use.graphId,
        version: use.version,
      })

      return { queryKey, queryFn, staleTime: Infinity }
    }),
  })

  if (!link || !nodeId) return link

  if (!spec) {
    // Without the spec the link stands as it is once loading failed (or there is no draft).
    const failed = isVersion ? version.isError : draft.isError || draft.data === null

    return failed ? link : null
  }

  const loaded: StoredVersion[] = pinned.flatMap((q) =>
    q.data ? [{ graphId: q.data.graph_id, version: q.data.version, spec: q.data.spec }] : [],
  )

  return nodeHome({ home: link, homeSpec: spec, nodeId, pinned: loaded })
}
