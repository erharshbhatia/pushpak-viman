/**
 * A graph id with no draft: start one from any
 * stored version (published or retired) or from an empty skeleton; an id the library does not
 * know yet starts a new graph of the chosen kind. Importing a document is on the New workflow
 * page.
 */
import { WarningCircleIcon } from "@phosphor-icons/react"
import { type ReactNode, useId, useState } from "react"
import { Link } from "react-router-dom"

import { graphTitle } from "@/entities/flow"
import { isGraphId } from "@/pages/draft/model/graph/graph-id"
import type { GraphKind } from "@/shared/api/builder/dto"
import { useGraphs } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/shared/ui/breadcrumb"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { OptionSelect } from "@/shared/ui/option-select"
import { PageSkeleton } from "@/shared/ui/page-skeleton"

import { useCreateDraft } from "../api/draft-queries"
import { isGraphKind, useGraphKinds } from "../api/use-graph-kinds"
import { card, heading, link, muted, note, smallLabel } from "./look"

/** The start screens' frame: where it sits, the heading, and the rest below. */
function StartScreen({
  crumb,
  title,
  headingTitle,
  description,
  testId,
  children,
}: {
  /** The last breadcrumb (the workflow's name, or the id typed). */
  crumb: string
  title: string
  /** The heading's tooltip. */
  headingTitle?: string
  description?: string
  testId?: string
  children: ReactNode
}) {
  return (
    <div className="flex flex-col gap-6 px-7 pt-5 pb-10" data-testid={testId}>
      <div className="flex flex-col gap-2.5">
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem>
              <BreadcrumbLink render={<Link to={routes.library()} />}>Workflows</BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbPage>{crumb}</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <h1 className={heading} title={headingTitle}>
          {title}
        </h1>
        {description ? <p className={muted}>{description}</p> : null}
      </div>
      {children}
    </div>
  )
}

/** The start screen for a graph id with no draft. */
export function NoDraft({ graphId }: { graphId: string }) {
  const versionId = useId()
  const graphs = useGraphs()
  const create = useCreateDraft()
  const [picked, setPicked] = useState<number | null>(null)

  const graph = graphs.data?.find((g) => g.graph_id === graphId)
  const versions = (graph?.versions ?? []).toSorted((a, b) => b.version - a.version)
  // The live version first, else the newest one not retired: a retired version is rarely the one
  // to change.
  const suggested =
    graph?.active ?? versions.find((v) => v.status !== "RETIRED")?.version ?? versions[0]?.version
  const version = picked ?? suggested ?? null

  if (graphs.isPending)
    return (
      <div className="p-10">
        <PageSkeleton label="Loading…" />
      </div>
    )

  if (graphs.isError)
    return (
      <div className="p-10">
        <ErrorAlert error={graphs.error} title="Could not load graphs" />
      </div>
    )

  if (!graph) return <NewGraphHere graphId={graphId} />

  const title = graphTitle(graph)

  return (
    <StartScreen
      crumb={title}
      title={title}
      headingTitle={`Id: ${graphId}`}
      description="This graph has no draft. A draft is the one working copy of a graph id."
      testId="no-draft"
    >
      <div className={cn(card, "flex w-full max-w-[640px] flex-col")}>
        {versions.length > 0 ? (
          <div className="flex items-end gap-2.5 border-b border-border px-4.5 py-4">
            <label htmlFor={versionId} className="flex min-w-0 flex-1 flex-col gap-1.5">
              <span className={smallLabel}>Version</span>
              <OptionSelect
                id={versionId}
                className="w-full font-regular"
                value={String(version ?? "")}
                data-testid="from-version"
                onValueChange={(next) => setPicked(Number(next))}
                options={versions.map((v) => ({
                  value: String(v.version),
                  label: `v${v.version} · ${v.status}${graph.active === v.version ? " · active" : ""}`,
                }))}
              />
            </label>
            <Button
              disabled={create.isPending || version === null}
              onClick={() => {
                if (version !== null)
                  create.mutate({ graphId, kind: graph.kind, fromVersion: version })
              }}
            >
              Start a draft from v{version}
            </Button>
          </div>
        ) : null}
        <div className="px-4.5 py-3.5">
          <Button
            variant="outline"
            size="sm"
            disabled={create.isPending}
            onClick={() => create.mutate({ graphId, kind: graph.kind, fromVersion: null })}
          >
            Start from an empty {graph.kind === "ROOT" ? "root graph" : "subgraph"}
          </Button>
        </div>
      </div>
      {create.isError ? (
        <div className="max-w-[640px]">
          <ErrorAlert error={create.error} title="Could not start the draft" />
        </div>
      ) : null}
    </StartScreen>
  )
}

function NewGraphHere({ graphId }: { graphId: string }) {
  const kindId = useId()
  const kinds = useGraphKinds()
  const create = useCreateDraft()
  const [kind, setKind] = useState<GraphKind | "">("")
  const chosen = kind || kinds[0] || ""

  if (!isGraphId(graphId))
    return (
      <StartScreen crumb={graphId} title={graphId}>
        <p className={cn(note.danger, "max-w-[640px]")}>
          <WarningCircleIcon weight="fill" aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          Not a valid graph id (lowercase letters, digits and _, starting with a letter).
        </p>
      </StartScreen>
    )

  return (
    <StartScreen crumb={graphId} title={`New graph ${graphId}`} testId="new-graph-here">
      <div className={cn(card, "flex w-full max-w-[640px] flex-col gap-3 px-4.5 py-4")}>
        <div className="flex items-end gap-2.5">
          <label htmlFor={kindId} className="flex min-w-0 flex-1 flex-col gap-1.5">
            <span className={smallLabel}>Kind</span>
            <OptionSelect
              id={kindId}
              className="w-full font-regular"
              value={chosen}
              onValueChange={(next) => {
                if (isGraphKind(next)) setKind(next)
              }}
              options={kinds.map((k) => ({ value: k, label: k }))}
            />
          </label>
          <Button
            disabled={create.isPending || !chosen}
            onClick={() => {
              if (chosen) create.mutate({ graphId, kind: chosen, fromVersion: null })
            }}
          >
            Create draft
          </Button>
        </div>
        <p className={muted}>
          Or{" "}
          <Link to={routes.newGraph()} className={link}>
            import a document
          </Link>
          .
        </p>
      </div>
      {create.isError ? (
        <div className="max-w-[640px]">
          <ErrorAlert error={create.error} title="Could not create the draft" />
        </div>
      ) : null}
    </StartScreen>
  )
}
