/**
 * `/`: every workflow by name, in the console frame, in two groups: the workflows customers start, then the reusable parts other
 * workflows use. Each row says whether it is live (or ready to use), whether changes are in
 * progress, when it last changed and by whom, with Test chat and Edit. Filterable; ids show only
 * as a tooltip.
 */
import { MagnifyingGlassIcon, PlusIcon, WarningCircleIcon } from "@phosphor-icons/react"
import { useId, useState } from "react"
import { Link } from "react-router-dom"

import { graphTitle, personName, shortDate } from "@/entities/flow"
import type { DraftSummary, GraphKind, GraphOverview } from "@/shared/api/builder/dto"
import { useDraftList, useGraphs } from "@/shared/api/builder/queries"
import { previewChatPath, routes } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import { isOneOf } from "@/shared/lib/guards"
import { Badge } from "@/shared/ui/badge"
import { buttonVariants } from "@/shared/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/shared/ui/empty"
import { ErrorDetails } from "@/shared/ui/error-details"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/shared/ui/input-group"
import { Label } from "@/shared/ui/label"
import {
  PageActions,
  PageDescription,
  PageHeader,
  PageHeading,
  PageTitle,
} from "@/shared/ui/page-header"
import { Skeleton } from "@/shared/ui/skeleton"
import { Switch } from "@/shared/ui/switch"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import {
  filterGraphs,
  lastChange,
  latestVersion,
  listStatus,
  NO_FILTER,
  type LibraryFilter,
} from "../model/filter"

const GROUPS: { kind: GraphKind; title: string; note: string }[] = [
  {
    kind: "ROOT",
    title: "Customer workflows",
    note: "Customers start these from a message or the main menu.",
  },
  {
    kind: "SUBGRAPH",
    title: "Reusable parts",
    note: "Other workflows use these; customers never start them directly.",
  },
]

/** The kind filter's choices, in the order the segmented control shows them. */
const KINDS = ["ALL", "ROOT", "SUBGRAPH"] as const

const KIND_LABEL = {
  ALL: "All",
  ROOT: "Customer workflows",
  SUBGRAPH: "Reusable parts",
} satisfies Record<(typeof KINDS)[number], string>

export function LibraryPage() {
  useSidebarRail()

  const graphs = useGraphs()
  const drafts = useDraftList()
  const [filter, setFilter] = useState<LibraryFilter>(NO_FILTER)
  const shown = graphs.data ? filterGraphs(graphs.data, filter) : []
  const draftOf = new Map((drafts.data ?? []).map((d) => [d.graph_id, d]))

  return (
    <>
      <PageHeader>
        <PageHeading>
          <PageTitle>Workflows</PageTitle>
          <PageDescription>
            Every conversation the assistant can have, and the reusable parts they share.
          </PageDescription>
        </PageHeading>
        <PageActions>
          <Link
            to={routes.newGraph()}
            data-testid="library-new-graph"
            className={cn(buttonVariants(), "pr-3.5 pl-3")}
          >
            <PlusIcon aria-hidden="true" />
            New workflow
          </Link>
        </PageActions>
      </PageHeader>

      <Toolbar
        filter={filter}
        onChange={setFilter}
        count={graphs.data ? `${shown.length} of ${graphs.data.length}` : null}
      />

      {graphs.isPending ? <LoadingRows /> : null}
      {graphs.isError ? <LoadError error={graphs.error} /> : null}
      {graphs.data ? (
        <div data-testid="graph-list" className="flex flex-col gap-6">
          {shown.length === 0 ? <NoMatch /> : null}
          {GROUPS.map((group) => (
            <GraphGroup
              key={group.kind}
              kind={group.kind}
              title={group.title}
              note={group.note}
              graphs={shown.filter((g) => g.kind === group.kind)}
              draftOf={draftOf}
            />
          ))}
        </div>
      ) : null}
    </>
  )
}

/** Search, the kind of workflow, "with changes in progress", and how many show. */
function Toolbar({
  filter,
  onChange,
  count,
}: {
  filter: LibraryFilter
  onChange: (filter: LibraryFilter) => void
  count: string | null
}) {
  const switchId = useId()

  return (
    <search className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-surface px-4 py-3">
      <InputGroup className="h-8 w-full max-w-[260px]">
        <InputGroupAddon>
          <MagnifyingGlassIcon />
        </InputGroupAddon>
        <InputGroupInput
          type="search"
          placeholder="Search by name"
          aria-label="Search graphs"
          value={filter.text}
          onChange={(event) => onChange({ ...filter, text: event.target.value })}
        />
      </InputGroup>
      <ToggleGroup
        variant="segmented"
        aria-label="Kind"
        value={[filter.kind]}
        onValueChange={(value) => {
          const kind = value[0]

          if (isOneOf(KINDS, kind)) onChange({ ...filter, kind })
        }}
      >
        {KINDS.map((kind) => (
          <ToggleGroupItem key={kind} value={kind}>
            {KIND_LABEL[kind]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <Label htmlFor={switchId} className="gap-2.5 font-regular text-gray-700">
        <Switch
          id={switchId}
          checked={filter.draftOnly}
          onCheckedChange={(checked) => onChange({ ...filter, draftOnly: checked })}
        />
        With changes in progress
      </Label>
      {count ? (
        <span
          className="ml-auto text-xs leading-xs text-text-tertiary tabular-nums"
          data-testid="graph-count"
        >
          {count}
        </span>
      ) : null}
    </search>
  )
}

function GraphGroup({
  kind,
  title,
  note,
  graphs,
  draftOf,
}: {
  kind: GraphKind
  title: string
  note: string
  graphs: GraphOverview[]
  draftOf: ReadonlyMap<string, DraftSummary>
}) {
  if (graphs.length === 0) return null

  return (
    <section
      aria-label={title}
      data-testid={`group-${kind}`}
      className="overflow-hidden rounded-lg border border-border bg-surface"
    >
      <header className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1 px-5 pt-4 pb-3">
        <h2 className="text-md leading-md font-semibold text-text">{title}</h2>
        <span className="text-sm leading-[18px] text-text-tertiary">{graphs.length}</span>
        <p className="text-sm leading-[18px] text-text-tertiary">· {note}</p>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-left">
          <thead>
            <tr className="h-9 border-y border-border bg-gray-25 text-xs leading-xs font-medium text-text-tertiary">
              <th scope="col" className="w-[34%] px-5 font-medium">
                Name
              </th>
              <th scope="col" className="w-[30%] px-3 font-medium">
                Status
              </th>
              <th scope="col" className="px-3 font-medium">
                Last changed
              </th>
              <th scope="col" className="px-5 text-right font-medium">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {graphs.map((g) => (
              <GraphRow key={g.graph_id} graph={g} draft={draftOf.get(g.graph_id) ?? null} />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function GraphRow({ graph: g, draft }: { graph: GraphOverview; draft: DraftSummary | null }) {
  const status = listStatus(g)
  const changed = lastChange(g, draft)
  const who = changed ? personName(changed.by) : null
  const chat = testChatPath(g)

  return (
    <tr
      data-testid="graph-row"
      data-graph-id={g.graph_id}
      className="h-12 border-b border-border last:border-b-0"
    >
      <td className="px-5">
        <Link
          to={routes.graph(g.graph_id)}
          title={`Id: ${g.graph_id}`}
          className="text-sm leading-[20px] font-medium text-text hover:text-primary hover:underline"
        >
          {graphTitle(g)}
        </Link>
      </td>
      <td className="px-3" data-testid="graph-status">
        <span className="flex flex-wrap items-center gap-1.5">
          <Badge variant={statusTone(g, status.tone)} dot>
            {status.label}
          </Badge>
          {g.draft_revision !== null ? (
            <Badge variant="warning" data-testid="graph-changes">
              Changes in progress
            </Badge>
          ) : null}
        </span>
      </td>
      <td className="px-3 text-sm leading-[20px] text-text-secondary tabular-nums">
        {changed ? `${shortDate(changed.at)}${who ? ` · ${who}` : ""}` : "—"}
      </td>
      <td className="px-5">
        <span className="flex items-center justify-end gap-1.5">
          {chat ? (
            <Link
              to={chat}
              title="A test chat on test systems: nothing reaches real customers or real systems."
              className={cn(buttonVariants({ variant: "ghost", size: "sm" }), "h-7 px-2.5")}
            >
              Test chat
            </Link>
          ) : null}
          <Link
            to={routes.draft(g.graph_id)}
            title={g.draft_revision !== null ? "Continue your changes" : "Start changing it"}
            className={cn(buttonVariants({ variant: "outline", size: "sm" }), "h-7 px-2.5")}
          >
            Edit
          </Link>
        </span>
      </td>
    </tr>
  )
}

/**
 * A test chat runs what customers would get (the live version, else the newest), or the
 * changes when nothing is stored yet.
 */
function testChatPath(g: GraphOverview): string | null {
  const version = g.active ?? latestVersion(g)

  if (version !== null) return previewChatPath({ kind: "version", graphId: g.graph_id, version })

  return g.draft_revision !== null ? previewChatPath({ kind: "draft", graphId: g.graph_id }) : null
}

/** Live green, a ready reusable part blue, anything not reachable grey. */
function statusTone(g: GraphOverview, tone: "on" | "off"): "success" | "brand" | "muted" {
  if (tone === "off") return "muted"

  return g.kind === "SUBGRAPH" ? "brand" : "success"
}

function LoadingRows() {
  return (
    <div
      aria-busy="true"
      aria-label="Loading workflows"
      className="overflow-hidden rounded-lg border border-border bg-surface"
    >
      <div className="border-b border-border px-5 py-4.5">
        <Skeleton className="h-3 w-44" />
      </div>
      {[1, 0.8, 0.6].map((opacity) => (
        <div
          key={opacity}
          className="flex h-12 items-center gap-6 border-b border-border px-5 last:border-b-0"
          style={{ opacity }}
        >
          <Skeleton className="h-2.5 w-44" />
          <Skeleton className="h-[18px] w-24 rounded-full" />
          <Skeleton className="h-2.5 w-24" />
        </div>
      ))}
    </div>
  )
}

function LoadError({ error }: { error: unknown }) {
  return (
    <div role="alert" className="rounded-lg border border-border bg-surface">
      <Empty className="py-9">
        <EmptyHeader className="gap-1.5">
          <EmptyMedia variant="danger">
            <WarningCircleIcon />
          </EmptyMedia>
          <EmptyTitle className="pt-1.5 text-md leading-md">Couldn't list the workflows</EmptyTitle>
          <EmptyDescription>
            <ErrorDetails error={error} />
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  )
}

function NoMatch() {
  return (
    <div className="rounded-lg border border-border bg-surface">
      <Empty className="py-9">
        <EmptyHeader className="gap-1.5">
          <EmptyMedia variant="icon">
            <MagnifyingGlassIcon />
          </EmptyMedia>
          <EmptyTitle className="pt-1.5 text-md leading-md">
            No workflow matches the filter
          </EmptyTitle>
          <EmptyDescription>Change the search or the filters.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  )
}
