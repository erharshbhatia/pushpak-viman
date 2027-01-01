/**
 * `/graphs/:graphId/diff?a=<v>&b=<v|draft>`, in the console frame: the structural diff of two versions, or of a version and the draft. The
 * canvas draws the union of both documents, so removed steps and lines stay visible, with added /
 * removed / changed marks; the side panel lists every change and clicking one focuses its step.
 * The flow canvas draws it read-only with the same marks, and a step clicked
 * there selects its change. A canvas page: the sidebar shows as its icon rail.
 */
import { useQuery } from "@tanstack/react-query"
import { useMemo, useRef, useState, type ReactNode } from "react"
import { Link, useSearchParams } from "react-router-dom"

import "@/shared/ui/legacy-canvas.css"
import { useCatalog, diffOverlay, graphTitle } from "@/entities/flow"
import { FlowView, type FlowFocus } from "@/features/flow-canvas"
import { useApi } from "@/shared/api/builder/api-context"
import { draftQuery, useGraphs, useVersion } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useGraphId } from "@/shared/hooks/use-graph-id"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import type { JsonObject } from "@/shared/lib/json"
import { parseVersion } from "@/shared/lib/parse-version"
import { Alert, AlertDescription } from "@/shared/ui/alert"
import { ErrorAlert } from "@/shared/ui/error-details"

import { cardsWithChangedMessages, plainChanges, sideLabel } from "../model/plainDiff"
import { ChangeList } from "./ChangeList"
import { DiffHeader, type DiffPick } from "./DiffHeader"

type Side = { version: number } | { draft: true }

const backLink = "font-medium text-primary underline-offset-2 hover:underline"

function sideOf(raw: string | null): Side | null {
  if (raw === "draft") return { draft: true }

  const version = parseVersion(raw)

  return version === null ? null : { version }
}

export function DiffPage() {
  const graphId = useGraphId()
  const [query, setQuery] = useSearchParams()
  const graphs = useGraphs()

  useSidebarRail()

  const a = parseVersion(query.get("a"))
  const rawB = query.get("b")
  const b = sideOf(rawB)
  const pick = (next: { a?: number; b?: string }) =>
    setQuery({ a: String(next.a ?? a ?? 1), b: next.b ?? rawB ?? "draft" })

  if (a === null || b === null) {
    const graph = graphs.data?.find((g) => g.graph_id === graphId)

    return (
      <Frame graphId={graphId} title={graphTitle(graph ?? { graph_id: graphId })} pick={null}>
        <Alert variant="warning" bordered role="alert">
          <AlertDescription>
            Pick two versions to compare.{" "}
            <Link to={routes.graph(graphId)} className={backLink}>
              Back to the workflow
            </Link>
            .
          </AlertDescription>
        </Alert>
      </Frame>
    )
  }

  return <DiffView key={`${graphId}:${a}:${rawB}`} graphId={graphId} a={a} b={b} onPick={pick} />
}

/** The header over a page with no canvas (no sides, no draft, loading, a failure). */
function Frame({
  graphId,
  title,
  pick,
  children,
}: {
  graphId: string
  title: string
  pick: DiffPick | null
  children: ReactNode
}) {
  return (
    <div className="flex min-h-svh flex-col">
      <DiffHeader graphId={graphId} title={title} pick={pick} marks={false} />
      <div className="max-w-[760px] px-7 py-6">{children}</div>
    </div>
  )
}

function useDraftDocument(graphId: string, enabled: boolean) {
  const api = useApi()

  // Same key and shape as the draft editor's query, so both share one cache entry.
  return useQuery({ ...draftQuery(api, graphId), enabled })
}

interface Loaded {
  spec: JsonObject
  layout: JsonObject | null
}

function DiffView({
  graphId,
  a,
  b,
  onPick,
}: {
  graphId: string
  a: number
  b: Side
  onPick: (next: { a?: number; b?: string }) => void
}) {
  const graphs = useGraphs()
  const catalog = useCatalog()
  const left = useVersion(graphId, a)
  const bVersion = "version" in b ? b.version : null
  const rightVersion = useVersion(graphId, bVersion ?? a)
  const draft = useDraftDocument(graphId, bVersion === null)
  const focusAsked = useRef(0)
  const [selected, setSelected] = useState<string | null>(null)
  // The flow canvas: the step a change in the side panel opens.
  const [flowFocus, setFlowFocus] = useState<FlowFocus | null>(null)

  // Query data keeps its identity until refetched, so these are stable memo inputs.
  const right: Loaded | null | undefined = useMemo(() => {
    if (bVersion !== null) {
      const v = rightVersion.data

      return v && { spec: v.spec, layout: v.layout }
    }

    if (draft.data === null) return null

    const d = draft.data?.draft

    return d && { spec: d.spec, layout: d.layout }
  }, [bVersion, rightVersion.data, draft.data])
  const leftData = left.data
  const overlay = useMemo(() => {
    if (!leftData || !right) return null

    const base = diffOverlay({
      a: leftData.spec,
      b: right.spec,
      layoutA: leftData.layout,
      layoutB: right.layout,
    })
    const changes = plainChanges({ diff: base.diff, a: leftData.spec, b: right.spec })
    // A card whose message changed is marked too: the message is part of the card.
    const nodes = new Map(base.highlight.nodes)

    for (const id of cardsWithChangedMessages(changes, base.diff)) {
      nodes.set(id, { kind: "changed", messages: ["its message changed"] })
    }

    return { ...base, changes, highlight: { ...base.highlight, nodes } }
  }, [leftData, right])

  const failed = [left, bVersion === null ? draft : rightVersion, catalog].find((q) => q.isError)
  const graph = graphs.data?.find((g) => g.graph_id === graphId)
  const versions = (graph?.versions ?? []).map((v) => v.version).toSorted((x, y) => y - x)
  const bLabel = sideLabel(bVersion ?? "draft")
  const aLabel = sideLabel(a)
  const title = graphTitle(graph ?? { graph_id: graphId })
  const pick: DiffPick = {
    a,
    b: bVersion,
    versions,
    offerDraft: graph?.draft_revision !== null || bVersion === null,
    onPick,
  }

  if (failed?.error)
    return (
      <Frame graphId={graphId} title={title} pick={pick}>
        <ErrorAlert error={failed.error} title="Could not load both sides of the diff" />
      </Frame>
    )

  if (right === null)
    return (
      <Frame graphId={graphId} title={title} pick={pick}>
        <div className="flex flex-col gap-1 rounded-lg border border-border bg-surface px-5 py-7">
          <p className="text-base leading-sm font-medium text-text">“{title}” has no draft.</p>
          <Link to={routes.graph(graphId)} className={backLink}>
            Back to the workflow
          </Link>
        </div>
      </Frame>
    )

  if (!overlay || !right || !leftData || !catalog.data)
    return (
      <Frame graphId={graphId} title={title} pick={null}>
        <p className="text-sm leading-sm text-text-secondary" aria-busy="true">
          Loading the diff…
        </p>
      </Frame>
    )

  const focus = (nodeId: string) => {
    setSelected(nodeId)
    focusAsked.current += 1
    setFlowFocus({ stepId: nodeId, key: focusAsked.current })
  }
  const name = `${title}: ${aLabel} → ${bLabel}`

  return (
    <div className="flex h-svh min-h-0 flex-col">
      <DiffHeader graphId={graphId} title={title} pick={pick} marks />
      <div className="flex min-h-0 flex-1">
        {/* The canvas keeps the builder's look until the draft editor moves over. */}
        <div className="builder-legacy viewer-canvas min-h-0 min-w-0 flex-1">
          <FlowView
            spec={overlay.document}
            layout={overlay.layout}
            highlight={overlay.highlight}
            focus={flowFocus}
            onSelect={setSelected}
            name={name}
          />
        </div>
        <aside
          aria-label="Changes"
          className="w-[380px] shrink-0 overflow-y-auto border-l border-border bg-surface"
        >
          <ChangeList
            diff={overlay.diff}
            changes={overlay.changes}
            a={leftData.spec}
            b={right.spec}
            aLabel={aLabel}
            bLabel={bLabel}
            selected={selected}
            onFocus={focus}
          />
        </aside>
      </div>
    </div>
  )
}
