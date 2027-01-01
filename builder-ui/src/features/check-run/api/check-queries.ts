/**
 * Scenario validation and check runs (§7): validate unsaved scenarios, queue a check
 * of the draft as saved, and poll it until it is PASSED, FAILED or ERROR. The run the UI is
 * following lives in the query cache under `queryKeys.latestCheck(graphId)` (the Publish tab
 * reads it, keyed by draft revision); after a reload it is found again from the audit trail
 * (`report.latestCheckId`).
 */
import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useCallback, useEffect } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type {
  CheckRequest,
  CheckRun,
  CheckRunKind,
  DraftWithEtag,
  EventPage,
} from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"
import type { JsonValue } from "@/shared/lib/json"

import { record } from "../model/diagnosis/read"
import { isTerminal, latestCheckId, readReport, versionCheckIds } from "../model/report"

/** How often a followed check run is polled until it finishes. */
export const CHECK_POLL_MS = 1500

interface FindLatestCheckInput {
  api: Pick<BuilderApi, "events" | "getCheck">
  graphId: string
  draft: DraftWithEtag
  kind: CheckRunKind
}

/** The id of the newest check of `kind` requested for this draft revision, from the audit trail. */
export async function findLatestCheck({ api, graphId, draft, kind }: FindLatestCheckInput) {
  let cursor: string | null = null

  do {
    const page: EventPage = await unwrap(api.events(graphId, { limit: 100, cursor }))
    let events = page.items

    for (;;) {
      const id = latestCheckId({
        events,
        revision: draft.draft.revision,
        draftCreatedAt: draft.draft.created_at,
      })

      if (!id) break

      const run = await unwrap(api.getCheck(id))

      if ((run.kind ?? "GATE") === kind) return id

      events = events.filter((event) => record(event.details).check_id !== id)
    }

    cursor = page.next_cursor
  } while (cursor)

  return null
}

/** Validate unsaved scenarios on the server, before they are saved. */
export function useValidateScenarios() {
  const api = useApi()

  return useMutation({
    mutationFn: (scenarios: JsonValue[]) => unwrap(api.validateScenarios(scenarios)),
  })
}

interface FollowedKeyInput {
  graphId: string
  draft: DraftWithEtag
  kind?: CheckRunKind
}

/** One key per draft generation (`created_at`; revisions restart at 1) and revision. */
export function followedKey({ graphId, draft, kind = "GATE" }: FollowedKeyInput) {
  return [
    ...(kind === "EXPLORE" ? queryKeys.latestExplore(graphId) : queryKeys.latestCheck(graphId)),
    draft.draft.created_at,
    draft.draft.revision,
  ] as const
}

interface LatestCheckIdQueryInput {
  api: BuilderApi
  graphId: string
  draft: DraftWithEtag
  kind: CheckRunKind
}

/** The id of the check the UI follows for this draft revision, found once in the audit trail. */
function latestCheckIdQuery({ api, graphId, draft, kind }: LatestCheckIdQueryInput) {
  return queryOptions({
    queryKey: followedKey({ graphId, draft, kind }),
    staleTime: Infinity, // a request here sets it; a new revision or draft is a new key
    queryFn: () => findLatestCheck({ api, graphId, draft, kind }),
  })
}

interface RequestExploreInput {
  api: ReturnType<typeof useApi>
  graphId: string
  suggestionIds: string[]
}

/** Queue an exploration run of the draft for the chosen suggestions. */
export function requestExplore({ api, graphId, suggestionIds }: RequestExploreInput) {
  return unwrap(api.requestCheck(graphId, { kind: "EXPLORE", suggestion_ids: suggestionIds }))
}

/** Queue an exploration run and follow it under the draft's explore key. */
export function useRequestExplore(graphId: string, draft: DraftWithEtag) {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: (ids: string[]) => requestExplore({ api, graphId, suggestionIds: ids }),
    onSuccess: async (run) => {
      const key = [...queryKeys.latestExplore(graphId), draft.draft.created_at, run.draft_revision]

      await client.cancelQueries({ queryKey: key })
      client.setQueryData(queryKeys.check(run.check_id), run)
      client.setQueryData(key, run.check_id)
      void client.invalidateQueries({ queryKey: queryKeys.events(graphId) })
    },
  })
}

/**
 * Run the tests: all of them, or the ones `body.scenario_ids` names (a subset never counts for
 * going live).
 */
export function useRequestCheck(graphId: string, draft: DraftWithEtag) {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: (body?: Partial<CheckRequest>) => unwrap(api.requestCheck(graphId, body)),
    onSuccess: async (run) => {
      // The run is followed under its own revision ("Save and run tests" saved a newer one
      // first); a read of the audit trail started before the request must not overwrite it.
      const followed = [
        ...queryKeys.latestCheck(graphId),
        draft.draft.created_at,
        run.draft_revision,
      ]

      client.setQueryData(queryKeys.check(run.check_id), run)
      await client.cancelQueries({ queryKey: followed })
      client.setQueryData(followed, run.check_id)
      void client.invalidateQueries({ queryKey: queryKeys.events(graphId) })
    },
  })
}

interface UseLatestCheckIdInput {
  graphId: string
  draft: DraftWithEtag
  kind?: CheckRunKind
}

/**
 * The id of the check of this draft revision: set when one is requested here, else read from the
 * audit trail.
 */
export function useLatestCheckId({ graphId, draft, kind = "GATE" }: UseLatestCheckIdInput) {
  const api = useApi()

  return useQuery(latestCheckIdQuery({ api, graphId, draft, kind }))
}

/** One check run by id; `useCheckRun` adds the polling. */
function checkRunQuery(api: BuilderApi, checkId: string) {
  return queryOptions({
    queryKey: queryKeys.check(checkId),
    queryFn: (): Promise<CheckRun> => unwrap(api.getCheck(checkId)),
  })
}

interface UseCheckRunInput {
  checkId: string | null | undefined
  paused?: boolean
  select?: (run: CheckRun) => CheckRun | undefined
}

/**
 * One check run, polled every `CHECK_POLL_MS` until it is terminal (or `paused`: the user stopped
 * following it). `select` keeps only the run it returns (undefined hides the run).
 */
export function useCheckRun({ checkId, paused = false, select }: UseCheckRunInput) {
  const api = useApi()

  return useQuery({
    ...checkRunQuery(api, checkId ?? ""),
    enabled: !!checkId,
    refetchInterval: (query) => {
      const data = query.state.data

      return paused || (data && isTerminal(data.status)) ? false : CHECK_POLL_MS
    },
    select,
  })
}

interface UseFollowedCheckInput {
  graphId: string
  draft: DraftWithEtag
  paused?: boolean
  kind?: CheckRunKind
}

/** The check the UI follows for this draft revision, polled until terminal unless `paused`. */
export function useFollowedCheck({
  graphId,
  draft,
  paused = false,
  kind = "GATE",
}: UseFollowedCheckInput) {
  const client = useQueryClient()
  const id = useLatestCheckId({ graphId, draft, kind })
  // Selected rather than copied: the result stays tracked, so a poll that changes nothing the
  // caller reads does not re-render it.
  const ofKind = useCallback(
    (data: CheckRun) => ((data.kind ?? "GATE") === kind ? data : undefined),
    [kind],
  )
  const run = useCheckRun({ checkId: id.data, paused, select: ofKind })
  const data = run.data

  useEffect(() => {
    if (data?.finished_at) void client.invalidateQueries({ queryKey: queryKeys.coverage(graphId) })
  }, [data?.finished_at, client, graphId])

  return { id, run }
}

/**
 * The newest test run this page saw for any revision of the draft: after an edit, the run of the
 * revision before stays visible, marked as from before the change, until the tests run again.
 */
export function usePreviousCheck(graphId: string, draft: DraftWithEtag): CheckRun | null {
  const client = useQueryClient()
  const prefix = queryKeys.latestCheck(graphId)
  // Only this draft's runs (`followedKey`: prefix, created_at, revision): a discarded draft's
  // are not its.
  const ids = client
    .getQueriesData<string | null>({ queryKey: prefix })
    .flatMap(([key, id]) =>
      key[prefix.length] === draft.draft.created_at && typeof id === "string" ? [id] : [],
    )
  const runs = ids.flatMap((id) => {
    const run = client.getQueryData<CheckRun>(queryKeys.check(id))

    return run !== undefined && (run.kind ?? "GATE") === "GATE" ? [run] : []
  })

  return runs.toSorted((a, b) => (b.draft_revision ?? 0) - (a.draft_revision ?? 0))[0] ?? null
}

/** How many pages of the audit trail the version-run lookup reads at most. */
const VERSION_RUN_PAGES = 10

interface FindVersionRunInput {
  api: Pick<BuilderApi, "events" | "getCheck">
  graphId: string
  version: number
  /** How many tests the version has: a run covering fewer is a single test's, not "all". */
  testCount: number
}

/**
 * The newest run of all a stored version's tests, from the audit trail (the API has no "last
 * run of a version" read). A run still going counts: its report fills in as it finishes.
 */
export async function findVersionRun({ api, graphId, version, testCount }: FindVersionRunInput) {
  let cursor: string | null = null

  // Ten pages of a hundred events reach far enough back; past that the page shows "Not run".
  for (let pages = 0; pages < VERSION_RUN_PAGES; pages += 1) {
    const page: EventPage = await unwrap(api.events(graphId, { limit: 100, cursor }))

    for (const id of versionCheckIds({ events: page.items, version })) {
      const run = await unwrap(api.getCheck(id))
      const covered = readReport(run.report)?.scenarios.length ?? 0

      if (!isTerminal(run.status) || covered >= testCount) return id
    }

    if (!page.next_cursor || page.next_cursor === cursor) return null

    cursor = page.next_cursor
  }

  return null
}

interface UseVersionRunIdInput {
  graphId: string
  version: number
  testCount: number
  /** The run named in the URL (`?check=`), which wins when there is one. */
  named: string | null
}

/**
 * The run a version's tests show: the one named in the URL, else the version's newest run of
 * all its tests (so the Tests page shows results however it was reached), else null.
 */
export function useVersionRunId({ graphId, version, testCount, named }: UseVersionRunIdInput) {
  const api = useApi()
  const last = useQuery({
    queryKey: [...queryKeys.events(graphId), "version-run", version, testCount],
    queryFn: () => findVersionRun({ api, graphId, version, testCount }),
    enabled: !named && testCount > 0,
  })

  return named ?? last.data ?? null
}
