/**
 * Draft editor, Canvas tab: the working copy on the canvas, and the editor panel
 * for the selected node (its type's editor from the registry, common fields, guard + skip, and
 * its edges). Canvas edits flow into the draft session; a save flushes the canvas first. The
 * last validation's findings mark nodes on the canvas and fields in the panel. `?focus=<node>`
 * (a preview's trace) opens that node once the canvas is drawn. The canvas is the flow canvas,
 * which edits and opens the panel beside it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { useSearchParams } from "react-router-dom"

import "@/shared/ui/legacy-canvas.css"
import {
  mergeBroken,
  stillBroken,
  formsOf,
  coverageEdgeStates,
  coverageView,
  documentToCanvas,
  deleteNodes,
  outgoingOf,
  diagnosticsHighlight,
  NO_HIGHLIGHT,
  type CanvasHighlight,
  type NodeHighlight,
  runKey,
  specNodeNames,
  exitsOf,
  plainDiagnostic,
  useNodeVocabulary,
  hasNode,
} from "@/entities/flow"
import { diagnosisRouteParam, withDiagnosisRoute } from "@/features/check-run"
import {
  type FlowEditing,
  type FlowFocus,
  FlowView,
  type OutlineStage,
  overlayRight,
  type SideExtras,
  useCanvasViews,
  useLinkedRun,
  ViewOverlays,
} from "@/features/flow-canvas"
import { useCoverage, usePaths, useSuggestions } from "@/shared/api/builder/queries"
import { useLatest } from "@/shared/hooks/use-latest"
import { installTestHook } from "@/shared/lib/canvas-test-hook"
import { defined } from "@/shared/lib/defined"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"

import { canvasStatus } from "../model/canvas-status"
import { useDraftContext } from "../model/context"
import type { EdgeTargetOption, IncomingView } from "../model/editors/types"
import { useFindingWords } from "../model/editors/use-finding-words"
import { useFlowHistory } from "../model/flow-history"
import { scrollToField } from "../model/focus-field"
import { idsFromNames } from "../model/graph/new-ids"
import { incomingViews, targetsOf, useFlowPanel } from "../model/use-flow-panel"
import { flowPanel } from "./editors/flow-panel"
import { DeleteNode } from "./editors/inline/DeleteNode"
import { editorFieldsOf } from "./editors/registry"

/** `base` with these steps' marks added (their messages after any the step already has). */
function withMarks(
  base: CanvasHighlight,
  marks: ReadonlyMap<string, NodeHighlight> | null,
): CanvasHighlight {
  if (!marks || marks.size === 0) return base

  const nodes = new Map(base.nodes)

  for (const [id, mark] of marks) {
    const seen = nodes.get(id)

    nodes.set(
      id,
      seen ? { ...seen, messages: [...(seen.messages ?? []), ...(mark.messages ?? [])] } : mark,
    )
  }

  return { ...base, nodes }
}

interface OpenInput {
  stepId: string | null
  pan: boolean
  select?: boolean
}

/**
 * The Canvas tab: the draft on the flow canvas. It edits through the draft session as the other
 * tabs do (`edit`, with undo in `pages/draft/model/flow-history.ts`); deleting a step other steps
 * lead to asks how to reconnect them first, and the steps a deletion left with a way out leading
 * nowhere are marked until they lead somewhere again.
 *
 * A click on a step opens the side column: the drawer's read-out over the node
 * editor panel (`pages/draft/model/use-flow-panel.ts`, drawn by `ui/editors/flow-panel.tsx`). A finding (`session.focus`), the step a
 * preview's trace links to (`?focus=`) or a step the panel asks for opens it and brings it into
 * view; a click on a line opens its step at that way out.
 *
 * The views bar: "Canvas | Outline" (the outline grouped by the
 * canvas's stages), "Show a path ▾" (a test, the last test chat, a route) lighting the path on
 * the canvas, and "Open stages on the path".
 */
export default function CanvasTab() {
  const { graphId, catalog, session, statusSlot } = useDraftContext()
  const [steps, setSteps] = useState<number | null>(null)
  const forms = useMemo(() => formsOf(catalog), [catalog])
  const vocabulary = useNodeVocabulary()
  const history = useFlowHistory(session)
  const [lost, setLost] = useState<ReadonlyMap<string, string[]>>(new Map())
  const [deleting, setDeleting] = useState<{
    id: string
    name: string
    incoming: IncomingView[]
    targets: EdgeTargetOption[]
  } | null>(null)
  const { spec, layout } = session.working
  const names = useMemo(() => specNodeNames(spec, vocabulary), [spec, vocabulary])
  // The last validation's findings, named as the canvas names steps (a step's problem
  // badge and the toolbar's count, as the old canvas showed them; "N problems inside" on stages).
  const findingWords = useFindingWords(spec, editorFieldsOf)
  const validation = session.validation
  const findings = useMemo(
    () =>
      validation
        ? diagnosticsHighlight(
            validation.result.diagnostics,
            (d) => plainDiagnostic({ d, source: null, names, words: findingWords }).sentence,
          )
        : NO_HIGHLIGHT,
    [validation, names, findingWords],
  )
  const problems = useMemo(() => {
    const out = new Map<string, number>()

    for (const [id, mark] of findings.nodes)
      out.set(
        id,
        mark.findings
          ? mark.findings.errors + mark.findings.warnings
          : (mark.messages?.length ?? 1),
      )

    return out
  }, [findings])
  // The steps a delete-with-reconnect sent elsewhere, marked changed until the next validation
  // (as the old canvas marked them).
  const [reconnected, setReconnected] = useState<{
    under: typeof validation
    nodes: ReadonlyMap<string, NodeHighlight>
  } | null>(null)

  // What the canvas opens: the step a preview's trace links to, a finding, or one the panel asks for.
  const linked = useSearchParams()[0].get("focus")
  const [focus, setFocus] = useState<FlowFocus | null>(
    linked ? { stepId: linked, key: "link" } : null,
  )
  const asked = useRef(0)
  const open = useCallback(({ stepId, pan, select = true }: OpenInput) => {
    asked.current += 1
    setFocus({ stepId, key: `open-${asked.current}`, pan, select })
  }, [])
  const finding = session.focus
  const [seenFinding, setSeenFinding] = useState<typeof finding>(null)

  if (finding !== seenFinding) {
    setSeenFinding(finding)

    if (finding) setFocus({ stepId: finding.nodeId, key: `finding-${finding.seq}` })
  }

  // A finding about one field opens the panel there.
  useEffect(
    () =>
      finding?.field?.length
        ? scrollToField({ nodeId: finding.nodeId, path: finding.field })
        : undefined,
    [finding],
  )

  const remove = useCallback(
    (ids: readonly string[], reconnectTo: string | null) => {
      const done = deleteNodes({ copy: { spec, layout }, ids, reconnectTo })

      history.commit(done.copy)
      setLost((now) => mergeBroken({ current: now, added: done.broken }))

      if (reconnectTo && ids.length === 1) {
        const gone = defined(ids[0], "ids[0]")
        const message = `its way to the deleted ‘${names.get(gone) ?? "step"}’ now goes to ‘${names.get(reconnectTo) ?? reconnectTo}’`
        const sources = [
          ...new Set(incomingViews({ spec, nodeId: gone, names }).map((e) => e.source)),
        ].filter((s) => s !== gone)

        setReconnected({
          under: validation,
          nodes: new Map(
            sources.map((s) => [
              s,
              { kind: "changed", messages: [message] } satisfies NodeHighlight,
            ]),
          ),
        })
      }
    },
    [spec, layout, history, names, validation],
  )

  // The marks a deletion left, while those ways out still lead nowhere.
  const broken = useMemo(() => {
    const out = new Map<string, string[]>()

    for (const [id, labels] of lost) {
      if (!hasNode(spec, id)) continue

      const still = stillBroken({ lost: labels, present: outgoingOf(spec, id).map((g) => g.label) })

      if (still.length) out.set(id, still)
    }

    return out
  }, [lost, spec])

  const editing = useMemo<FlowEditing>(
    () => ({
      catalog,
      forms,
      commit: history.commit,
      undo: history.undo,
      redo: history.redo,
      canUndo: history.canUndo,
      canRedo: history.canRedo,
      broken,
      requestDelete: (ids) => {
        const one = ids.length === 1 ? defined(ids[0], "ids[0]") : null
        const incoming = one ? incomingViews({ spec, nodeId: one, names }) : []

        if (!one || incoming.length === 0) {
          remove(ids, null)

          return
        }

        setDeleting({
          id: one,
          name: names.get(one) ?? "this step",
          incoming,
          targets: targetsOf({ spec, layout, forms, names }),
        })
      },
    }),
    [catalog, forms, history, broken, spec, layout, names, remove],
  )

  const panelFor = useFlowPanel({ graphId, session, forms, names, history, open, remove })
  const details = useCallback(
    (stepId: string, side: SideExtras) => flowPanel(panelFor(stepId), side),
    [panelFor],
  )

  // The path and outline views, on the stages the canvas shows.
  const coverage = useCoverage(graphId, session.server.draft.revision)
  const suggestions = useSuggestions({
    graphId,
    status: undefined,
    revision: session.server.draft.revision,
  })
  const suggestionId = useSearchParams()[0].get("suggestion")
  const planned = suggestions.data?.find((suggestion) => suggestion.id === suggestionId)
  const plannedPaths = usePaths({
    graphId,
    settings: { criterion: planned?.criterion ?? "EDGES", max_paths: 1000 },
    revision: session.server.draft.revision,
  })
  const coverageStates = useMemo(
    () => (coverage.data ? coverageEdgeStates(coverage.data, exitsOf(spec, vocabulary)) : null),
    [coverage.data, spec, vocabulary],
  )
  const [stages, setStages] = useState<readonly OutlineStage[]>([])
  const linkedRun = useLinkedRun(runKey({ kind: "draft", graph_id: graphId }))
  const views = useCanvasViews({
    planned,
    plannedPaths: plannedPaths.data?.paths,
    stages,
    spec,
    scenarios: session.working.scenarios,
    runKey: runKey({ kind: "draft", graph_id: graphId }),
    focus: (nodeId, select) => open({ stepId: nodeId, pan: true, select }),
    openRun: linkedRun.traversalId,
  })
  const pathHighlight = views.highlight
  const marked = reconnected && reconnected.under === validation ? reconnected.nodes : null
  const [routeParams, setRouteParams] = useSearchParams()
  const routeText = routeParams.get("diagnosisRoute")
  const diagnosisRoute = useMemo(() => diagnosisRouteParam(routeText), [routeText])
  const highlight = useMemo(
    () =>
      withDiagnosisRoute({
        highlight: pathHighlight(withMarks(findings, marked)),
        route: diagnosisRoute,
        exits: exitsOf(spec, vocabulary),
      }),
    [pathHighlight, findings, marked, diagnosisRoute, spec, vocabulary],
  )
  const exits = useMemo(
    () => documentToCanvas({ spec, layout, forms }).edges.length,
    [spec, layout, forms],
  )

  // The Playwright hook (development only), as the old canvas installs it.
  const latest = useLatest(session.working)
  const savedSpec = useLatest(session.server.draft.spec)

  // A save (or a validation) gives each new step whose id the builder made up the id of the name
  // typed since, as the old canvas's save did. The open step stays open under its
  // new id. Leaving the tab hands the same over, so a save from another tab does it too.
  const shownStep = useRef<string | null>(null)
  const { registerFlush, update } = session

  useEffect(() => {
    const read = () => {
      const named = idsFromNames(latest.current, savedSpec.current)

      if (named.renamed.size === 0) return null

      const to = shownStep.current ? named.renamed.get(shownStep.current) : undefined

      if (to) open({ stepId: to, pan: false })

      return named.copy
    }
    const unregister = registerFlush(read)

    return () => {
      unregister()
      const last = read()

      if (last) update(last)
    }
  }, [registerFlush, update, open, latest, savedSpec])
  useEffect(
    () =>
      installTestHook({
        focus: (id) => open({ stepId: id, pan: true }),
        nodes: () =>
          documentToCanvas({ spec: latest.current.spec, layout: latest.current.layout, forms })
            .nodes,
        edges: () =>
          documentToCanvas({ spec: latest.current.spec, layout: latest.current.layout, forms })
            .edges,
        snapshot: () => latest.current,
      }),
    [open, forms, latest],
  )

  // The steps line sits in the editor's header; the row above the canvas shows only notices.
  const status = (
    <span
      data-testid="canvas-status"
      data-nodes={steps ?? undefined}
      data-edges={steps === null ? undefined : exits}
    >
      {steps === null ? "Drawing…" : canvasStatus({ nodes: steps, edges: exits, autoPlaced: null })}
      {session.dirty ? " · unsaved changes" : ""}
    </span>
  )
  const notices =
    Boolean(linkedRun.problem) ||
    Boolean(diagnosisRoute) ||
    (views.coverage && (Boolean(coverage.data) || coverage.isError))

  return (
    <div className="canvas-tab">
      {statusSlot ? createPortal(status, statusSlot) : null}
      {notices ? (
        <div
          className="status"
          style={{
            padding: "1px 16px",
            display: "flex",
            flexWrap: "wrap",
            gap: 16,
            alignItems: "center",
          }}
        >
          {linkedRun.problem ? (
            <output className="muted" data-testid="run-problem">
              {linkedRun.problem}
            </output>
          ) : null}
          {diagnosisRoute && (
            <output className="settings-row">
              Planned: dashed purple · Taken: solid blue · Warning: different here{" "}
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  const next = new URLSearchParams(routeParams)

                  next.delete("diagnosisRoute")
                  setRouteParams(next)
                }}
              >
                Clear diagnosis route
              </Button>
            </output>
          )}
          {views.coverage && coverage.data && (
            <span className="settings-row">
              {coverageView(coverage.data).label}
              <progress
                max={100}
                value={coverageView(coverage.data).percent}
                aria-label={coverageView(coverage.data).label}
              />
            </span>
          )}
          {views.coverage && coverage.isError && (
            <ErrorAlert error={coverage.error} title="Could not read coverage" />
          )}
        </div>
      ) : null}
      <div className="canvas-split">
        <div className="canvas-area" style={{ display: "flex" }}>
          <FlowView
            spec={spec}
            layout={layout}
            name={graphId}
            editing={editing}
            highlight={highlight}
            coverage={views.coverage ? coverageStates : null}
            openStagesOnPath={views.openStages}
            onStages={setStages}
            overlay={<ViewOverlays views={views} />}
            overlayRight={overlayRight(views)}
            focus={focus}
            onSelect={(stepId) => {
              shownStep.current = stepId
            }}
            problems={problems}
            details={details}
            onOpenExit={(stepId, label) =>
              scrollToField({ nodeId: stepId, path: ["edges", label] })
            }
            views={views}
            onArranged={(summary) => setSteps(summary.steps)}
          />
          {deleting && (
            <div className="canvas-dialog" data-testid="delete-dialog">
              <DeleteNode
                nodeId={deleting.name}
                canvasId={deleting.id}
                incoming={deleting.incoming}
                targets={deleting.targets}
                startAsking
                onCancel={() => setDeleting(null)}
                onDelete={(to) => {
                  remove([deleting.id], to)
                  setDeleting(null)
                }}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
