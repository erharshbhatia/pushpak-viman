/**
 * A canvas opened on a test chat's run (`?run=<preview>:<traversal>`): reads that run's
 * report, so the link works in a new tab and after a reload while the test chat is open. The
 * report is read again when the chat moves on (its turns or its clock); reading it counts as use
 * of the test chat, so it is never polled on its own.
 */
import { queryOptions, useQuery } from "@tanstack/react-query"
import { useEffect } from "react"
import { useSearchParams } from "react-router-dom"

import { recordReport, runKey } from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { PreviewTraversal } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { previewKeys } from "@/shared/api/builder/preview-keys"
import { previewSessionQuery } from "@/shared/api/builder/preview-queries"
import { defined } from "@/shared/lib/defined"

/** The URL parameter that opens the canvas on a test chat's run. */
export const RUN_PARAM = "run"

/** A test chat's run as the URL names it. */
export interface RunLink {
  previewId: string
  traversalId: string
}

interface RunParamInput {
  previewId: string
  traversalId: string
}

/** The `run` parameter's value for a test chat's run. */
export function runParam({ previewId, traversalId }: RunParamInput): string {
  return `${previewId}:${traversalId}`
}

/** The run a `run` parameter names, or null when it names none. */
export function parseRunParam(raw: string | null): RunLink | null {
  const match = /^([^:]+):([^:]+)$/.exec(raw ?? "")

  return match
    ? { previewId: defined(match[1], "match[1]"), traversalId: defined(match[2], "match[2]") }
    : null
}

/** The run a page was opened on, or why it is not shown. */
export interface LinkedRun {
  /** The run the page was opened on (its traversal), or null. */
  traversalId: string | null
  /** Why it is not shown, when it is not. */
  problem: string | null
}

interface LinkedReportQueryInput {
  api: BuilderApi
  previewId: string
  traversalId: string
  moved: string
}

/** A linked run's report as the chat stood at `moved` (its turns and clock); a move reads it again. */
function linkedReportQuery({ api, previewId, traversalId, moved }: LinkedReportQueryInput) {
  return queryOptions({
    queryKey: [...previewKeys.traversal({ previewId, traversalId }), "linked", moved],
    queryFn: (): Promise<PreviewTraversal> =>
      unwrap(api.previewTraversal({ previewId, traversalId })),
    staleTime: Infinity,
  })
}

/** `key`: the workflow on this page (`runKey`); a run of another one is not shown here. */
export function useLinkedRun(key: string): LinkedRun {
  const api = useApi()
  const link = parseRunParam(useSearchParams()[0].get(RUN_PARAM))
  const previewId = link?.previewId ?? ""
  const traversalId = link?.traversalId ?? ""
  const session = useQuery({
    ...previewSessionQuery(api, previewId),
    enabled: link !== null,
    retry: false,
  })
  const data = session.data ?? null
  const moved = data ? `${data.turns}:${data.world.clock_at}` : ""
  const report = useQuery({
    ...linkedReportQuery({ api, previewId, traversalId, moved }),
    enabled: data !== null,
    placeholderData: (previous) => previous,
    retry: false,
  })
  const read = report.data ?? null
  const here = data !== null && runKey(data.target) === key

  useEffect(() => {
    if (data && read && here)
      recordReport({ target: data.target, installedAs: data.target.installed_as, report: read })
  }, [data, read, here])

  if (!link) return { traversalId: null, problem: null }

  if (session.isError || report.isError)
    return { traversalId: null, problem: "This test chat has ended, so its run cannot be shown." }

  if (data && !here)
    return { traversalId: null, problem: "This run is of another version of the workflow." }

  return { traversalId, problem: null }
}
