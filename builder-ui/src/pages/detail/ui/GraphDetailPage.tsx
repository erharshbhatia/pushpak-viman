/**
 * `/graphs/:graphId`, in the console frame: the name, who
 * starts it and whether it is live; a card to work with your changes or any version (test chat,
 * open it, run all its tests); then its versions as Live / Ready / Previous / Draft with their
 * lifecycle actions, comparing and exporting, and its
 * history. The id is only a tooltip.
 */
import { MagnifyingGlassIcon } from "@phosphor-icons/react"
import { Link, useSearchParams } from "react-router-dom"

import { graphTitle, startedBy } from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { useGraphs } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useGraphId } from "@/shared/hooks/use-graph-id"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { Badge } from "@/shared/ui/badge"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/shared/ui/breadcrumb"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/shared/ui/empty"
import { PageActions, PageHeader, PageHeading, PageTitle } from "@/shared/ui/page-header"
import { PageSkeleton } from "@/shared/ui/page-skeleton"

import { statusBadges } from "../model/graphStatus"
import { pickWork, WORK_PARAM, type Work } from "../model/work"
import { CompareAndExport } from "./CompareAndExport"
import { DuplicateDialog } from "./DuplicateDialog"
import { History } from "./History"
import { Failure } from "./notices"
import { Section } from "./Section"
import { Versions } from "./Versions"
import { WorkCard } from "./WorkCard"

export function GraphDetailPage() {
  useSidebarRail()

  const graphId = useGraphId()
  const graphs = useGraphs()

  if (graphs.isPending) return <PageSkeleton label="Loading the workflow" />

  if (graphs.isError) return <Failure error={graphs.error} title="Could not list the graphs" />

  const graph = graphs.data.find((g) => g.graph_id === graphId)

  if (!graph) return <NoSuchWorkflow title={graphTitle({ graph_id: graphId })} />

  return <GraphDetail graph={graph} />
}

function GraphDetail({ graph }: { graph: GraphOverview }) {
  const [params, setParams] = useSearchParams()

  const graphId = graph.graph_id
  const versions = graph.versions.toSorted((x, y) => y.version - x.version)
  const hasDraft = graph.draft_revision !== null
  const work = pickWork(graph, params.get(WORK_PARAM))

  const choose = (next: Work) => {
    const kept = new URLSearchParams(params)

    kept.set(WORK_PARAM, String(next))
    kept.delete("check") // a run shown belongs to what was picked before
    setParams(kept, { replace: true })
  }

  return (
    <>
      <Header graph={graph} />

      <WorkCard graph={graph} versions={versions} work={work} onChoose={choose} />

      <Section
        title="Versions"
        meta={versionsMeta(versions.length, hasDraft)}
        open
        testId="versions-section"
        aside={
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.tasks, anchor: "undo" })}
            label="versions and undo"
            testId="help-detail"
          />
        }
      >
        <Versions graphId={graphId} />
      </Section>

      {versions.length > 0 ? (
        <Section
          title="Compare and export"
          meta="See what changed between versions, or download one"
          testId="detail-more"
        >
          <CompareAndExport graphId={graphId} versions={versions} hasDraft={hasDraft} />
        </Section>
      ) : null}

      <Section
        title="History"
        meta="Who changed, tested and made versions live"
        testId="history-section"
      >
        <History graphId={graphId} />
      </Section>
    </>
  )
}

function versionsMeta(count: number, hasDraft: boolean): string {
  if (count === 0) return "None yet"

  const versions = `${count} ${count === 1 ? "version" : "versions"}`

  return hasDraft ? `${versions}, and your changes` : versions
}

/** Breadcrumb, name, who starts it, whether customers can reach it, and Duplicate. */
function Header({ graph }: { graph: GraphOverview }) {
  const title = graphTitle(graph)
  const status = statusBadges(graph)

  return (
    <PageHeader>
      <PageHeading className="gap-1.5">
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem>
              <BreadcrumbLink render={<Link to={routes.library()} />}>Workflows</BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbPage>{title}</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <div className="flex flex-wrap items-center gap-2.5">
          <PageTitle title={`Id: ${graph.graph_id}`} data-testid="graph-title">
            {title}
          </PageTitle>
          <Badge variant={graph.kind === "SUBGRAPH" ? "brand" : "neutral"}>
            Started by {startedBy(graph.kind).toLowerCase()}
          </Badge>
        </div>
        <div className="flex flex-wrap items-center gap-2" data-testid="graph-status">
          <Badge variant={status.reach.tone} dot={status.reach.tone === "success"}>
            {status.reach.label}
          </Badge>
          {status.changes ? <Badge variant="warning">Unpublished changes</Badge> : null}
        </div>
      </PageHeading>
      <PageActions>
        <DuplicateDialog graph={graph} />
      </PageActions>
    </PageHeader>
  )
}

function NoSuchWorkflow({ title }: { title: string }) {
  return (
    <div className="rounded-lg border border-border bg-surface">
      <Empty className="py-9">
        <EmptyHeader className="gap-1.5">
          <EmptyMedia variant="icon">
            <MagnifyingGlassIcon />
          </EmptyMedia>
          <EmptyTitle className="pt-1.5 text-md leading-md">
            <h1>{title}</h1>
          </EmptyTitle>
          <EmptyDescription>
            No such workflow.{" "}
            <Link to={routes.library()} className="text-primary hover:underline">
              Back to the workflows
            </Link>
            .
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  )
}
