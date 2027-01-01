/**
 * `/graphs/:graphId/v/:version`, in the console frame: a
 * read-only canvas of one stored version, root or subgraph. The header names it and
 * links to all versions and the one before; the side panel shows the selected step's read-out,
 * or the version's facts, the subgraphs it pins, every non-node section and the YAML export.
 * The step reads out only there: the canvas opens no drawer of its own on this page.
 * `?focus=<node>` (a preview's trace) opens with that node selected and in view. The flow
 * canvas draws it with the canvas bar (views, stages, display, zoom). A canvas page:
 * the sidebar shows as its icon rail.
 */
import { useMemo, useRef, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"

import "@/shared/ui/legacy-canvas.css"
import {
  useCatalog,
  coverageEdgeStates,
  NO_HIGHLIGHT,
  runKey,
  exitsOf,
  useNodeVocabulary,
  specNode,
} from "@/entities/flow"
import {
  type FlowFocus,
  FlowView,
  type OutlineStage,
  overlayRight,
  type StepFacts,
  useCanvasViews,
  useLinkedRun,
  ViewOverlays,
} from "@/features/flow-canvas"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { useGraphs, useVersion, useVersionCoverage } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useGraphId } from "@/shared/hooks/use-graph-id"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { parseVersion } from "@/shared/lib/parse-version"
import { ErrorAlert } from "@/shared/ui/error-details"
import { PageSkeleton } from "@/shared/ui/page-skeleton"

import { StepPanel } from "./StepPanel"
import { VersionFacts } from "./VersionFacts"
import { VersionHeader } from "./VersionHeader"

const NO_SPEC: JsonObject = {}
const NO_SCENARIOS: JsonValue[] = []

export function VersionPage() {
  const graphId = useGraphId()
  const version = parseVersion(useParams().version)

  useSidebarRail()

  if (version === null)
    return (
      <div className="p-10">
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
      </div>
    )

  return <VersionView key={`${graphId}@${version}`} graphId={graphId} version={version} />
}

function VersionView({ graphId, version }: { graphId: string; version: number }) {
  const stored = useVersion(graphId, version)
  const coverage = useVersionCoverage(graphId, version)
  const vocabulary = useNodeVocabulary()
  const catalog = useCatalog()
  const graphs = useGraphs()
  const focus = useSearchParams()[0].get("focus")
  const linkedRun = useLinkedRun(runKey({ kind: "version", graph_id: graphId, version }))
  const focusAsked = useRef(0)
  const [selected, setSelected] = useState<string | null>(null)
  const [status, setStatus] = useState("Drawing…")
  // The flow canvas: the step to open (the trace's, or an edge target in the side panel).
  const [flowFocus, setFlowFocus] = useState<FlowFocus | null>(
    focus ? { stepId: focus, key: "link" } : null,
  )
  // The path and outline views, read-only like the rest of the page.
  const [stages, setStages] = useState<readonly OutlineStage[]>([])
  // What the flow canvas knows of each step's ways out (loops, failures), for the step panel.
  const [facts, setFacts] = useState<StepFacts | null>(null)

  const coverageStates = useMemo(
    () =>
      coverage.data && stored.data
        ? coverageEdgeStates(coverage.data, exitsOf(stored.data.spec, vocabulary))
        : null,
    [coverage.data, stored.data, vocabulary],
  )

  const showStep = (nodeId: string, select = true) => {
    focusAsked.current += 1
    setFlowFocus({ stepId: nodeId, key: focusAsked.current, select })
  }
  const closeStep = () => {
    setSelected(null)
    focusAsked.current += 1
    setFlowFocus({ stepId: null, key: focusAsked.current })
  }
  const views = useCanvasViews({
    stages,
    spec: stored.data?.spec ?? NO_SPEC,
    scenarios: stored.data?.scenarios ?? NO_SCENARIOS,
    runKey: runKey({ kind: "version", graph_id: graphId, version }),
    focus: showStep,
    openRun: linkedRun.traversalId,
  })
  const pathHighlight = views.highlight
  const highlight = useMemo(() => pathHighlight(NO_HIGHLIGHT), [pathHighlight])

  if (stored.isError)
    return (
      <div className="p-10">
        <ErrorAlert error={stored.error} title={`Could not load ${graphId}@${version}`} />
      </div>
    )

  if (catalog.isError)
    return (
      <div className="p-10">
        <ErrorAlert error={catalog.error} title="Could not load the catalog" />
      </div>
    )

  if (stored.isPending || catalog.isPending)
    return (
      <div className="p-10">
        <PageSkeleton label={`Loading ${graphId}@${version}…`} />
      </div>
    )

  const v = stored.data
  const graph: GraphOverview | null = graphs.data?.find((g) => g.graph_id === graphId) ?? null
  const node = selected ? specNode(v.spec, selected) : null

  return (
    <div className="flex h-svh min-h-0 flex-col">
      <VersionHeader version={v} graph={graph} status={status} />
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          {linkedRun.problem || (views.coverage && coverage.isError) ? (
            <div className="flex flex-col gap-2 border-b border-border bg-surface px-4 py-2">
              {linkedRun.problem ? (
                <output
                  className="text-sm leading-sm text-text-secondary"
                  data-testid="run-problem"
                >
                  {linkedRun.problem}
                </output>
              ) : null}
              {views.coverage && coverage.isError ? (
                <ErrorAlert error={coverage.error} title="Could not read coverage" />
              ) : null}
            </div>
          ) : null}
          {/* The canvas keeps the builder's look until the draft editor moves over. */}
          <div className="builder-legacy viewer-canvas min-h-0 flex-1">
            <div className="viewer-canvas-area">
              <FlowView
                spec={v.spec}
                layout={v.layout}
                name={`${graphId}@${version}`}
                highlight={highlight}
                coverage={views.coverage ? coverageStates : null}
                views={views}
                openStagesOnPath={views.openStages}
                onStages={setStages}
                overlay={<ViewOverlays views={views} />}
                overlayRight={overlayRight(views)}
                onArranged={({ steps }) => setStatus(`${steps} steps · read-only`)}
                focus={flowFocus}
                onSelect={setSelected}
                readOut="page"
                onStepFacts={setFacts}
              />
            </div>
          </div>
        </div>
        <aside
          aria-label="Details"
          className="w-[380px] shrink-0 overflow-y-auto border-l border-border bg-surface"
        >
          {node && selected ? (
            <StepPanel
              nodeId={selected}
              spec={v.spec}
              back={`${graphId}@${version}`}
              onBack={closeStep}
              onFocus={showStep}
              facts={facts}
            />
          ) : (
            <VersionFacts version={v} active={graph ? graph.active : undefined} />
          )}
        </aside>
      </div>
    </div>
  )
}
