/**
 * `/graphs/:graphId/v/:version/tests`, in the console frame: a published version's tests, read
 * only. The list on the left (each test's result from the last run of this version), and on the
 * right either the Overview (Run all tests and that run's report) or the picked test
 * (`?test=<id>`). A version never changes: "Add a test" and "Edit this test" open the workflow's
 * draft Tests tab, starting the draft from this version when there is none. The run followed is
 * `?check=`, as on the version's canvas page.
 */
import { PlusIcon } from "@phosphor-icons/react"
import { useQuery } from "@tanstack/react-query"
import { useMemo } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"

import { graphTitle, nodeName } from "@/entities/flow"
import { scenarioId, usePreviewOptions } from "@/entities/scenario"
import {
  CHECK_PARAM,
  readReport,
  useCheckRun,
  useVersionRunId,
  VersionTests,
  type ReportContext,
} from "@/features/check-run"
import { scenarioSummary } from "@/features/test-reading"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphVersion } from "@/shared/api/builder/dto"
import { draftQuery, useGraphs, useVersion } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useGraphId } from "@/shared/hooks/use-graph-id"
import { cn } from "@/shared/lib/cn"
import { parseVersion } from "@/shared/lib/parse-version"
import { Badge } from "@/shared/ui/badge"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/shared/ui/breadcrumb"
import { Button, buttonVariants } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { PageActions, PageHeader, PageHeading, PageTitle } from "@/shared/ui/page-header"
import { PageSkeleton } from "@/shared/ui/page-skeleton"

import { useOpenInDraft } from "../../api/use-open-in-draft"
import { draftReach, reachWords, type DraftReach } from "../../model/draft-reach"
import { readTest } from "../../model/read-test"
import { TestList } from "./TestList"
import { TestView } from "./TestView"

const TEST_PARAM = "test"

export function VersionTestsPage() {
  const graphId = useGraphId()
  const version = parseVersion(useParams().version)

  if (version === null)
    return (
      <div className="rounded-lg border border-border bg-surface px-6 py-9 text-center">
        <p className="text-md leading-md font-semibold text-text" role="alert">
          Not a version number.
        </p>
        <Link
          to={routes.graph(graphId)}
          className="mt-1 inline-block text-sm font-medium text-primary hover:underline"
        >
          Back to {graphId}
        </Link>
      </div>
    )

  return <VersionTestsView key={`${graphId}@${version}`} graphId={graphId} version={version} />
}

function VersionTestsView({ graphId, version }: { graphId: string; version: number }) {
  const api = useApi()
  const stored = useVersion(graphId, version)
  const graphs = useGraphs()
  const draft = useQuery(draftQuery(api, graphId))

  if (stored.isError)
    return <ErrorAlert error={stored.error} title={`Could not load ${graphId}@${version}`} />

  if (stored.isPending) return <PageSkeleton label="Loading the tests" />

  const graph = graphs.data?.find((g) => g.graph_id === graphId) ?? null

  return (
    <>
      {draft.isError ? (
        <ErrorAlert error={draft.error} title="Could not read your changes in progress" />
      ) : null}
      <TestsOfVersion
        version={stored.data}
        title={graphTitle(graph ?? { graph_id: graphId })}
        live={graph?.active === version}
        reach={draft.isSuccess ? draftReach(draft.data) : undefined}
      />
    </>
  )
}

interface TestsOfVersionProps {
  version: GraphVersion
  title: string
  live: boolean
  /** The draft, null when there is none; undefined while it loads or when it could not be read. */
  reach: DraftReach | null | undefined
}

function TestsOfVersion({ version: v, title, live, reach }: TestsOfVersionProps) {
  const [params, setParams] = useSearchParams()
  const options = usePreviewOptions()
  const opener = useOpenInDraft({
    graphId: v.graph_id,
    kind: v.kind,
    version: v.version,
  })
  const runId = useVersionRunId({
    graphId: v.graph_id,
    version: v.version,
    testCount: v.scenarios.length,
    named: params.get(CHECK_PARAM),
  })
  const followed = useCheckRun({ checkId: runId })

  const picked = params.get(TEST_PARAM)
  // A run of another version's tests (a link kept across versions) is not this page's.
  const shownRun = followed.data && followed.data.graph_version === v.version ? followed.data : null
  const results = useMemo(
    () => new Map((readReport(shownRun?.report)?.scenarios ?? []).map((r) => [r.id, r])),
    [shownRun],
  )
  const customers = options.data?.customers
  const tests = useMemo(
    () =>
      v.scenarios.map((scenario, index) => ({
        id: scenarioId(scenario, index),
        test: readTest(scenario, v.spec),
        summary: scenarioSummary(scenario, { customers: customers ?? [], spec: v.spec }),
      })),
    [v.scenarios, v.spec, customers],
  )
  const context = useMemo<ReportContext>(
    () => ({
      scenarios: v.scenarios,
      nameOf: (path) => nodeName(path),
      linkOf: (path) =>
        `${routes.version(v.graph_id, v.version)}?focus=${encodeURIComponent(path.split("/").pop() ?? path)}`,
    }),
    [v.scenarios, v.graph_id, v.version],
  )
  const current = tests.find((t) => t.id === picked) ?? null
  const reachSentence =
    reach === undefined
      ? null
      : reachWords({ reach, version: v.version, retired: v.status === "RETIRED" })

  const pick = (id: string | null) => {
    const next = new URLSearchParams(params)

    if (id) next.set(TEST_PARAM, id)
    else next.delete(TEST_PARAM)

    setParams(next, { replace: true })
  }

  return (
    <div className="flex flex-col gap-5" data-testid="version-tests-page">
      <PageHeader>
        <PageHeading className="gap-1.5">
          <Breadcrumb>
            <BreadcrumbList>
              <BreadcrumbItem>
                <BreadcrumbLink render={<Link to={routes.library()} />}>Workflows</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbLink render={<Link to={routes.graph(v.graph_id)} />}>
                  {title}
                </BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbLink render={<Link to={routes.version(v.graph_id, v.version)} />}>
                  Version {v.version}
                </BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbPage>Tests</BreadcrumbPage>
              </BreadcrumbItem>
            </BreadcrumbList>
          </Breadcrumb>
          <div className="flex flex-wrap items-center gap-2.5">
            <PageTitle title={`${v.graph_id}@${v.version}`}>Tests of version {v.version}</PageTitle>
            {live ? (
              <Badge variant="success" dot>
                Live
              </Badge>
            ) : null}
            <Badge variant="outline">Read-only</Badge>
          </div>
          <p className="m-0 text-sm leading-sm text-text-secondary">
            Published versions can’t change. To add or edit a test, open your changes.
          </p>
        </PageHeading>
        <PageActions>
          <Link
            to={routes.version(v.graph_id, v.version)}
            className={cn(buttonVariants({ variant: "outline" }))}
          >
            Open the canvas
          </Link>
          <Button
            data-testid="version-add-test"
            disabled={reach === undefined || opener.isPending}
            title={reachSentence ?? undefined}
            onClick={() => opener.mutate(null)}
          >
            <PlusIcon aria-hidden="true" />
            Add a test
          </Button>
        </PageActions>
      </PageHeader>

      {opener.isError ? (
        <ErrorAlert error={opener.error} title="Could not open your changes" />
      ) : null}

      <div className="flex min-h-[560px] overflow-hidden rounded-lg border border-border bg-surface">
        <TestList
          rows={tests.map((t) => ({
            id: t.id,
            title: t.test.title,
            summary: t.summary,
            status: results.get(t.id)?.status,
          }))}
          picked={current?.id ?? null}
          onPick={pick}
        />
        <div className="min-w-0 flex-1 overflow-y-auto bg-canvas p-5">
          {current ? (
            <TestView
              id={current.id}
              position={{ n: tests.indexOf(current) + 1, of: tests.length }}
              test={current.test}
              result={results.get(current.id)}
              context={context}
              reach={reach}
              version={v.version}
              opening={opener.isPending}
              onEdit={() => opener.mutate(current.id)}
            />
          ) : (
            <section className="flex flex-col gap-3" data-testid="version-tests-overview-panel">
              <h2 className="m-0 text-md leading-md font-semibold text-text">Overview</h2>
              <VersionTests version={v} />
            </section>
          )}
        </div>
      </div>
    </div>
  )
}
