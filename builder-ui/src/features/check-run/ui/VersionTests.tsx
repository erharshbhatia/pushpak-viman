/**
 * A version's own tests, on the detail page's "Work with" card and the version view:
 * how many there are, "Run all tests" (as the version is, on test systems), and that run's
 * results. Nothing is drafted and the run never counts for going live. The run shown is the one
 * in the URL (`?check=`, set by Run all tests), else the version's newest run of all its tests. The results are the Tests
 * tab's report, kept in its builder look until that tab moves to the console.
 */
import { PlayIcon } from "@phosphor-icons/react"
import { useMutation } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { useSearchParams } from "react-router-dom"

import { useApi } from "@/shared/api/builder/api-context"
import type { GraphVersion } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { useVersion } from "@/shared/api/builder/queries"
import { Button } from "@/shared/ui/button"
import { ErrorAlert as Failure } from "@/shared/ui/error-details"

import { useCheckRun, useVersionRunId } from "../api/check-queries"
import { isTerminal } from "../model/report"
import { CheckRunView } from "./CheckReport"

import "@/shared/ui/scenarios.css"

/** The URL parameter holding the version run followed (shared with the version's Tests page). */
export const CHECK_PARAM = "check"

/** The picked version's tests, read from the stored version. */
export function PickedVersionTests({
  graphId,
  version,
  children,
}: {
  graphId: string
  version: number
  /** Links before "Run all tests" (the workflow page's "See all tests"). */
  children?: ReactNode
}) {
  const stored = useVersion(graphId, version)

  if (stored.isError) return <Failure error={stored.error} title="Could not read the version" />

  if (!stored.data)
    return <p className="text-sm leading-sm text-text-tertiary">Loading the tests…</p>

  return <VersionTests version={stored.data}>{children}</VersionTests>
}

/** The tests of a version already loaded. */
export function VersionTests({
  version: v,
  label = "Run all tests",
  children,
}: {
  version: GraphVersion
  /** Links before the run button. */
  children?: ReactNode
  /** The run button's words before any run ("Run tests" on the version's own page). */
  label?: string
}) {
  const api = useApi()
  const [params, setParams] = useSearchParams()

  const checkId = useVersionRunId({
    graphId: v.graph_id,
    version: v.version,
    testCount: v.scenarios.length,
    named: params.get(CHECK_PARAM),
  })
  const run = useCheckRun({ checkId })
  const request = useMutation({
    mutationFn: () => unwrap(api.runVersionTests({ graphId: v.graph_id, version: v.version })),
    onSuccess: (started) => {
      const next = new URLSearchParams(params)

      next.set(CHECK_PARAM, started.check_id)
      setParams(next, { replace: true })
    },
  })

  const count = v.scenarios.length
  // A run of another version's tests (a link kept across versions) is not shown here.
  const shown = run.data && run.data.graph_version === v.version ? run.data : null
  const running = request.isPending || (shown !== null && !isTerminal(shown.status))

  return (
    <section aria-label="Tests" data-testid="version-tests" className="flex flex-col gap-3">
      {count === 0 ? (
        <div className="flex flex-col gap-2">
          <p className="m-0 text-sm leading-sm text-text-tertiary">This version has no tests.</p>
          {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <div className="flex min-w-0 flex-col gap-0.5">
            <p className="m-0 text-sm leading-sm font-semibold text-text">
              {count} {count === 1 ? "test" : "tests"}
            </p>
            <p className="m-0 text-xs leading-xs text-text-tertiary">
              They run on this version as it is, on test systems. Nothing changes, and the run does
              not count for going live.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-4">
            {children}
            <Button
              variant="outline"
              size="sm"
              data-testid="version-run-tests"
              disabled={running}
              onClick={() => request.mutate()}
            >
              <PlayIcon aria-hidden="true" />
              {runLabel({ running, ranBefore: shown !== null, label })}
            </Button>
          </div>
        </div>
      )}
      {request.isError ? <Failure error={request.error} title="Could not run the tests" /> : null}
      {run.isError ? <Failure error={run.error} title="Could not read the results" /> : null}
      {shown ? (
        <div className="builder-legacy rounded-md border border-border bg-surface p-3">
          <CheckRunView run={shown} />
        </div>
      ) : null}
    </section>
  )
}

interface RunLabelInput {
  running: boolean
  ranBefore: boolean
  label: string
}

function runLabel({ running, ranBefore, label }: RunLabelInput): string {
  if (running) return "Running…"

  return ranBefore ? "Run the tests again" : label
}
