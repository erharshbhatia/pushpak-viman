/**
 * The version view's header: where it sits (Workflows / workflow / Version N), its name, where
 * the version stands (Live, Previous, …), who starts it, the canvas's status line, and links to
 * all versions and to what changed since the version before.
 */
import { Link } from "react-router-dom"

import { graphTitle, startedBy } from "@/entities/flow"
import { GROUP_LOOK, versionGroup } from "@/entities/version"
import type { GraphOverview, GraphVersion } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Badge } from "@/shared/ui/badge"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/shared/ui/breadcrumb"
import { buttonVariants } from "@/shared/ui/button"

export function VersionHeader({
  version: v,
  graph,
  status,
}: {
  version: GraphVersion
  /** The workflow from the list (title, live version); null until the list loads. */
  graph: GraphOverview | null
  /** "29 steps · read-only", or "Drawing…" before the canvas is drawn. */
  status: string
}) {
  const title = graphTitle(graph ?? { graph_id: v.graph_id })
  const look = graph ? GROUP_LOOK[versionGroup(graph, v)] : null

  return (
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 border-b border-border bg-surface px-7 pt-5 pb-4.5">
      <div className="flex min-w-0 flex-col gap-2.5">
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
              <BreadcrumbPage>Version {v.version}</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-lg leading-lg font-semibold tracking-snug text-text">
            {title} · Version {v.version}
          </h1>
          {look ? (
            <Badge variant={look.tone} dot={look.tone === "success"}>
              {look.label}
            </Badge>
          ) : null}
          <Badge variant={v.kind === "SUBGRAPH" ? "brand" : "neutral"}>
            Started by {startedBy(v.kind).toLowerCase()}
          </Badge>
          <span className="text-sm leading-[18px] text-text-tertiary" data-testid="view-status">
            {status}
          </span>
        </div>
      </div>
      <div className="flex items-center gap-2">
        {v.version > 1 ? (
          <Link
            to={routes.diff({ graphId: v.graph_id, a: v.version - 1, b: v.version })}
            className={cn(buttonVariants({ variant: "ghost", size: "sm" }))}
          >
            Compare with version {v.version - 1}
          </Link>
        ) : null}
        <Link
          to={routes.graph(v.graph_id)}
          className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
        >
          All versions
        </Link>
      </div>
    </header>
  )
}
