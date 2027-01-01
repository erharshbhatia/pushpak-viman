/**
 * The flow canvas: a workflow drawn the n8n way. Lays the document out (model →
 * rows → ELK, the arrangement with the best Fit wins; steps the author placed stay where they
 * were put, `positions.ts`), draws it, and opens the details drawer on a click. A small toolbar
 * finds steps, fits and zooms, draws every exit and picks the layout. The layout numbers
 * ("quality bar") are a development aid only.
 *
 * With `editing` (the draft) it also edits (`features/flow-canvas/model/use-flow-edits.ts`):
 * palette, drag, connect, reconnect, delete, undo/redo, tidy up, copy/paste/duplicate, "What
 * happens next?". Keys, while the canvas (not a field) has the keyboard: Delete/Backspace, Ctrl/⌘
 * Z, Shift+Ctrl/⌘ Z or Ctrl/⌘ Y, Ctrl/⌘ C / V / D, Escape (closes a question, then the drawer, then
 * the selection). Without `editing` nothing can change (version and diff pages).
 *
 * Stages (`stages.ts`): a flow with two or more stages is laid out one band per stage,
 * each framed with its name, step count and problems. Stages collapse to one card each (a view:
 * never an edit, never a stored position), "Collapse all" / "Expand all" then Fit; zoomed out
 * below 30% the stage view shows one tile per stage. A step asked for (a finding, the drawer)
 * opens its stage first. On the draft the author renames, merges, splits, moves steps between
 * stages and re-suggests them (`features/flow-canvas/model/use-flow-edits.ts`), saved in
 * `layout.stages` only.
 *
 * The side column: with `details` (the draft) a click on a step opens, beside the
 * canvas, the drawer as a compact read-out (what it does, the start, its stage, the lines out and
 * in) with the page's node editor below it; a click on a line opens its step there at that way
 * out (`onOpenExit`). Without `details` the drawer opens over the canvas, read-only. A step asked
 * for (`focus`: a finding, a new lookup, a renamed id) is selected, its stage opened, and the view
 * moves to it. The canvas reports what is selected (`onSelect`), e.g. for the version page's panel.
 *
 * Views and marks: the page's views (`views`, shown in `ui/bar/CanvasBar.tsx`) show a path through
 * `highlight.path` (its steps and lines lit, the rest dimmed, stage cards and tiles lit too;
 * `openStagesOnPath` opens the collapsed stages it passes through) and draws its step strip and
 * outline over the canvas (`overlay`, with `overlayRight` kept clear by Fit). A diff's marks come
 * in `highlight.nodes` / `highlight.edges` (`marks.ts`). The search box (Ctrl/⌘ F) finds steps by
 * their words; Enter shows the next one, opening its stage first. The layout is chosen for the
 * canvas's measured size (the side panel of the version and diff pages included), measured again
 * when it is resized (debounced, rounded); a drawing placed by hand is never laid out again for it.
 */
import { ReactFlowProvider, type ReactFlowInstance } from "@xyflow/react"

import "@xyflow/react/dist/style.css"
import "./flow.css"
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react"

import type { CoverageState, CanvasHighlight, Stage, StoryVocabulary } from "@/entities/flow"
import { exitOfEdgeId, hasNode } from "@/entities/flow"
import { useLatest } from "@/shared/hooks/use-latest"
import type { JsonObject } from "@/shared/lib/json"

import type { Arranged } from "../model/arrange"
import type { BarLayout, BarZoom, CanvasBarProps } from "../model/canvas-bar"
import type { FlowModel } from "../model/flow-model"
import { fitZoomFor, nameScaleAt, TOP_RESERVE } from "../model/metrics"
import { isStageCard, stageBounds, type StageTile } from "../model/stage-frames"
import type { StageActions } from "../model/stage-nodes"
import { useArrange, type FlowCanvasSummary } from "../model/use-arrange"
import { useArrangedReports, type StepFacts } from "../model/use-arranged-reports"
import { useCanvasKeys } from "../model/use-canvas-keys"
import { useCanvasRoom } from "../model/use-canvas-room"
import { useCanvasSearch } from "../model/use-canvas-search"
import { useCanvasStages } from "../model/use-canvas-stages"
import type { CanvasViews } from "../model/use-canvas-views"
import { useDrawing } from "../model/use-drawing"
import { useFit } from "../model/use-fit"
import { useFitRequest } from "../model/use-fit-request"
import { useFlowEdits, type DrawerEdits, type FlowEditing } from "../model/use-flow-edits"
import { usePanToStep } from "../model/use-pan-to-step"
import { useProblemCycle } from "../model/use-problem-cycle"
import { useRun } from "../model/use-run"
import { useShowStep, type FlowFocus, type PanTo } from "../model/use-show-step"
import { createZoomStore, useZoomValue, type ZoomStore } from "../model/zoom"
import { CanvasBar } from "./bar/CanvasBar"
import { Canvas } from "./Canvas"
import { FailPanel, LayoutNumbers, Legend, StartHere } from "./CanvasPanels"
import { Drawer } from "./Drawer"
import type { SideExtras } from "./ExitTags"
import { FlowQuestion } from "./FlowQuestion"
import { Palette } from "./Palette"
import { RunCard } from "./RunCard"
import { sideOf } from "./side-column"

/** The stage's style: CSS properties plus its `--name-scale` custom property. */
type StageStyle = CSSProperties & { "--name-scale": number }
const DRAWER_WIDTH = 420

export interface FlowCanvasProps {
  coverage?: ReadonlyMap<string, CoverageState> | null
  spec: JsonObject
  vocabulary: StoryVocabulary
  /** The views (Canvas | Outline, Show a path, coverage, open stages) drawn in the bar. */
  views?: CanvasViews | null
  /**
   * Where a selected step reads out on a read-only canvas: in the drawer over the canvas
   * (default), or on the page beside it (`page`: no drawer; the page shows `onSelect`'s step).
   */
  readOut?: "drawer" | "page"
  /** The facts the drawer reads a step's ways out from, for a page that shows the step itself. */
  onStepFacts?: (facts: StepFacts) => void
  /** Accessible name of the canvas region. */
  name: string
  onArranged?: (summary: FlowCanvasSummary) => void
  /** The draft's layout: steps placed by hand keep their spot (`layout.nodes.<id>.flow`). */
  layout?: JsonObject | null
  /** Editing (the draft); left out, the canvas only reads. */
  editing?: FlowEditing
  /**
   * Open this step (a finding, a step just made elsewhere): its stage opens first, then the view
   * moves to it.
   */
  focus?: FlowFocus | null
  /** The step selected now (null: none), reported on every change. */
  onSelect?: (stepId: string | null) => void
  /**
   * The editor for the selected step, drawn in the side column under the drawer's read-out (the
   * draft's node panel). Left out, the drawer opens over the canvas on its own.
   */
  details?: (stepId: string, side: SideExtras) => ReactNode
  /** A line was clicked (with `details`): its step is open, show this way out of it. */
  onOpenExit?: (stepId: string, label: string) => void
  /** Findings per step (step id → count), for "N problems inside" on stages. */
  problems?: ReadonlyMap<string, number>
  /** The stages shown (saved or suggested), e.g. for the outline's headings. */
  onStages?: (stages: readonly Stage[]) => void
  /**
   * Marks to draw: a shown path (`path`) and a diff's added, removed, changed.
   */
  highlight?: CanvasHighlight | null
  /** A shown path opens the collapsed stages it passes through. */
  openStagesOnPath?: boolean
  /** Drawn over the canvas: the views' step strip and outline. */
  overlay?: ReactNode
  /** Screen px the overlay takes on the canvas's right; Fit keeps the flow clear of it. */
  overlayRight?: number
  /**
   * A small read-only drawing beside something else: no toolbar, stages, legend or
   * drawer.
   */
  compact?: boolean
}

const NO_PROBLEMS: ReadonlyMap<string, number> = new Map()

/** The canvas bar, reading the zoom percent itself so a zoom frame redraws only the bar. */
function ZoomedCanvasBar({
  zoomStore,
  zoom,
  ...bar
}: Omit<CanvasBarProps, "zoom"> & { zoomStore: ZoomStore; zoom: Omit<BarZoom, "percent"> }) {
  const percent = useZoomValue(zoomStore, (z) => Math.round(z * 100))

  return <CanvasBar {...bar} zoom={{ ...zoom, percent }} />
}

/** The flow drawn as a canvas: read-only, or the draft's editor when `editing` is given. */
export function FlowCanvas(props: FlowCanvasProps) {
  const { spec, vocabulary, name, onArranged } = props
  const layoutDoc = props.layout ?? null
  const editing = props.editing ?? null
  const compact = props.compact ?? false
  const [showAll, setShowAll] = useState(false)
  const [layout, setLayout] = useState<BarLayout>("auto")
  const [arranged, setArranged] = useState<Arranged | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [zoomStore] = useState(() => createZoomStore(1))
  const [fitZoom, setFitZoom] = useState<number | null>(null)
  const [numbers, setNumbers] = useState(false)
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const [pickedLine, setPickedLine] = useState<string | null>(null)
  /** A Fit asked for while rendering (a step's stage opened from outside), counted. */
  const [fitAsked, setFitAsked] = useState(0)
  const fitSeen = useRef(0)
  /** Collapsed stages: a view only (never saved, never an undo step). */
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set())
  const problems = props.problems ?? NO_PROBLEMS
  const rf = useRef<ReactFlowInstance | null>(null)
  const stageRef = useRef<HTMLDivElement | null>(null)
  const rootRef = useRef<HTMLElement | null>(null)
  const bodyRef = useRef<HTMLDivElement | null>(null)
  const searchRef = useRef<HTMLInputElement | null>(null)
  /** Fit again once the next arrangement is drawn (first draw, layout choice, tidy up). */
  const fitRequest = useFitRequest()
  /**
   * A step to bring into view once it is drawn (`focus`); `n` counts the asks, `panDone` the
   * last one shown.
   */
  const [panTo, setPanTo] = useState<PanTo | null>(null)
  const panDone = useRef(0)
  const [ready, setReady] = useState(false)
  const reported = useLatest(onArranged)

  const room = useCanvasRoom(bodyRef)
  const { stored, placedByHand, roomKey } = useArrange({
    spec,
    vocabulary,
    layout: layoutDoc,
    showAll,
    choice: layout,
    collapsed,
    fitAsked,
    fitSeenRef: fitSeen,
    fitRequest,
    editable: editing !== null,
    room,
    reportedRef: reported,
    setArranged,
    setError,
  })
  const { laid, model, shownStages, byStep, frames, bounds, collapsedNow } = useDrawing({
    arranged,
    stored,
    collapsed,
  })

  useArrangedReports({
    arranged,
    shownStages,
    onStages: props.onStages,
    onStepFacts: props.onStepFacts,
  })

  /** Collapse or open stages; the automatic layout closes up, so it fits again. */
  const zoomStage = useRef<string | null>(null)
  const setCollapsedView = useCallback(
    (next: ReadonlySet<string>, then: "fit" | "keep" | { zoomTo: string }) => {
      if (then === "fit" || (then === "keep" && !placedByHand)) fitRequest.ask()

      if (typeof then === "object") zoomStage.current = then.zoomTo

      setCollapsed(next)
    },
    [placedByHand, fitRequest],
  )

  const overlayRight = props.overlayRight ?? 0
  const { fitNow, onReady } = useFit({
    flowRef: rf,
    stageRef,
    laid,
    bounds,
    frames,
    overlayRight,
    zoomStore,
    setFitZoom,
    setReady,
    zoomStageRef: zoomStage,
    fitRequest,
    panDoneRef: panDone,
    compact,
  })

  const centre = useCallback(() => {
    const el = stageRef.current?.getBoundingClientRect()

    if (!el || !rf.current) return { x: 0, y: 0 }

    return rf.current.screenToFlowPosition({ x: el.left + el.width / 2, y: el.top + el.height / 2 })
  }, [])
  const clearPicks = useCallback(() => {
    setPicked(new Set())
    setPickedLine(null)
  }, [])
  const refit = fitRequest.ask

  // Kept stable so the edit callbacks (and the drawn nodes after them) aren't rebuilt each render.
  const stagesInput = useMemo(
    () => (shownStages.length ? { shown: shownStages, frames, byStep } : null),
    [shownStages, frames, byStep],
  )
  const edits = useFlowEdits({
    editing,
    spec,
    layout: layoutDoc,
    model: arranged?.model ?? null,
    laid,
    centre,
    selected,
    select: setSelected,
    picked,
    pickedLine,
    clearPicks,
    refit,
    stages: stagesInput,
    expanded: arranged?.expanded ?? null,
  })

  // A shown path (the views bar) lights its steps; asked to, it opens the stages it passes through.
  const highlight = props.highlight ?? null
  const marks = highlight?.path ?? null
  const { openStep, bringIntoView } = useShowStep({
    arranged,
    shownStages,
    collapsedNow,
    setCollapsedView,
    setCollapsed,
    setSelected,
    setPanTo,
    setFitAsked,
    placedByHand,
    focus: props.focus ?? null,
    marks,
    openOnPath: props.openStagesOnPath ?? false,
  })
  const { search, matchSet } = useCanvasSearch({
    spec,
    vocabulary,
    arranged,
    searchRef,
    bringIntoView,
  })
  const problemsButton = useProblemCycle({ highlight, arranged, bringIntoView })

  // The room on the right the drawer (read-only pages) and the views' strip cover.
  const readsInDrawer = props.readOut !== "page"
  const opensDrawer = readsInDrawer && !props.details && !compact && panTo?.select !== false
  const covered = (opensDrawer ? DRAWER_WIDTH + 12 : 0) + overlayRight

  usePanToStep({
    flowRef: rf,
    stageRef,
    panTo,
    panDoneRef: panDone,
    laid,
    ready,
    covered,
    compact,
  })

  // The selection, reported (a step that is gone is not selected).
  const shown = selected !== null && hasNode(spec, selected) ? selected : null
  const selectSeen = useLatest(props.onSelect)

  useEffect(() => {
    selectSeen.current?.(shown)
  }, [shown, selectSeen])

  /** A line clicked while the side column is offered: its step opens at that way out. */
  const details = props.details
  const onOpenExit = props.onOpenExit
  const openLine = useCallback(
    (lineId: string) => {
      if (!details || !arranged || !laid) return

      const line = arranged.model.edges.find((e) => e.id === lineId)
      const source = line ? (laid.nodes.get(line.source)?.node.stepId ?? null) : null
      const exit =
        source && line?.stepEdges[0] ? exitOfEdgeId({ source, edgeId: line.stepEdges[0] }) : null

      if (!source) return

      setSelected(source)

      if (exit) onOpenExit?.(source, exit.label)
    },
    [details, arranged, laid, onOpenExit],
  )

  const stageActions = useMemo<StageActions>(
    () => ({
      collapse: (stageId, closed) => {
        const next = new Set(collapsedNow)

        if (closed) next.add(stageId)
        else next.delete(stageId)

        setCollapsedView(next, "keep")
      },
      openTile: (tile: StageTile) => {
        if (!tile.stageId) return

        const next = new Set([...collapsedNow].filter((id) => id !== tile.stageId))

        if (next.size !== collapsedNow.size) setCollapsedView(next, { zoomTo: tile.stageId })
        else {
          const frame = stageBounds(frames, tile.stageId)

          if (frame) void rf.current?.fitBounds(frame, { padding: 0.15, duration: 200 })
        }
      },
      rename: edits.stages?.rename,
      merge: edits.stages?.merge,
      split: edits.stages?.split,
    }),
    [collapsedNow, frames, setCollapsedView, edits.stages],
  )

  useCanvasKeys({ rootRef, searchRef, edits, editing, selected, setSelected, clearPicks })

  const { stageView, canvasStages } = useCanvasStages({
    laid,
    model,
    shownStages,
    frames,
    problems,
    marks,
    zoomStore,
    compact,
    actions: stageActions,
  })

  // A test chat's run on the shown path.
  const showFrame = useCallback(
    (frame: { x: number; y: number; width: number; height: number }) => {
      const el = stageRef.current

      if (!el || !rf.current) return

      // Clear of the strip, as Fit is.
      const space = { width: el.clientWidth - overlayRight, height: el.clientHeight - TOP_RESERVE }
      const z = Math.min(1, fitZoomFor({ width: frame.width, height: frame.height, canvas: space }))
      const x = (space.width - frame.width * z) / 2 - frame.x * z
      const y = TOP_RESERVE + (space.height - frame.height * z) / 2 - frame.y * z

      void rf.current.setViewport({ x, y, zoom: z }, { duration: 250 })
    },
    [overlayRight],
  )
  const runLayer = useRun({
    run: highlight?.run ?? null,
    spec,
    model,
    laid,
    vocabulary,
    onOpenStep: compact ? undefined : openStep,
    onInsideDrawn: showFrame,
    canOpen: !compact,
  })

  const nameScale = useZoomValue(zoomStore, nameScaleAt)
  // React sets a `--` key with style.setProperty; CSSProperties lists no custom properties.
  const stageStyle: StageStyle = { "--name-scale": nameScale }
  const m = arranged?.metrics
  const devNumbers = import.meta.env.DEV && numbers && m

  return (
    <section
      ref={rootRef}
      className={`flow-canvas${editing ? " is-editing" : ""}${compact ? " is-compact" : ""}`}
      data-testid="flow-canvas"
      data-editable={editing ? "true" : undefined}
      data-placed={placedByHand ? stored.size : undefined}
      data-fit-zoom={fitZoom ?? undefined}
      data-room={roomKey ?? undefined}
      data-steps={m?.steps}
      data-stages={shownStages.length || undefined}
      data-collapsed={shownStages.length ? collapsedNow.size : undefined}
      data-stage-view={stageView ? "true" : undefined}
      aria-label={name}
    >
      {compact ? null : (
        <ZoomedCanvasBar
          zoomStore={zoomStore}
          views={props.views ?? null}
          search={search}
          editing={
            editing
              ? {
                  canUndo: editing.canUndo,
                  canRedo: editing.canRedo,
                  undo: editing.undo,
                  redo: editing.redo,
                  canTidy: placedByHand,
                  tidy: edits.tidyUp,
                  duplicate:
                    selected || picked.size > 0
                      ? { step: edits.duplicate, branch: edits.duplicateBranch }
                      : null,
                }
              : null
          }
          stages={
            shownStages.length > 0
              ? {
                  allCollapsed: collapsedNow.size === shownStages.length,
                  allOpen: collapsedNow.size === 0,
                  collapseAll: () =>
                    setCollapsedView(new Set(shownStages.map((st) => st.id)), "fit"),
                  expandAll: () => setCollapsedView(new Set(), "fit"),
                  resuggest: edits.stages
                    ? { enabled: edits.stages.saved, run: edits.stages.resuggest }
                    : null,
                }
              : null
          }
          problems={problemsButton}
          display={{
            showAll,
            setShowAll: (on) => {
              fitRequest.ask()
              setShowAll(on)
            },
            layout,
            setLayout: (next) => {
              fitRequest.ask()
              setLayout(next)
            },
            layoutFixed: placedByHand,
            byStage: shownStages.length > 0,
            numbers: import.meta.env.DEV ? { on: numbers, set: setNumbers } : null,
          }}
          zoom={{
            fit: () => fitNow(200),
            zoomIn: () => void rf.current?.zoomIn({ duration: 150 }),
            zoomOut: () => void rf.current?.zoomOut({ duration: 150 }),
            actualSize: () => void rf.current?.zoomTo(1, { duration: 150 }),
          }}
        />
      )}

      <div className="flow-body" ref={bodyRef}>
        {editing && <Palette catalog={editing.catalog} onAdd={edits.addType} />}
        <div
          className={`flow-stage${nameScale > 1.15 ? " far" : ""}${shown && !details && readsInDrawer ? " has-drawer" : ""}`}
          ref={stageRef}
          style={stageStyle}
        >
          {error && <div className="error">{error}</div>}
          {!arranged && !error && <div className="loading">Drawing…</div>}
          {arranged && laid && (
            <ReactFlowProvider>
              <Canvas
                laid={laid}
                stages={canvasStages}
                runNodes={marks?.nodes ?? null}
                runEdges={marks?.edges ?? null}
                coverage={props.coverage}
                diff={highlight}
                matches={matchSet}
                entry={arranged.model.entry || null}
                selected={selected}
                picked={picked}
                pickedLine={pickedLine}
                usualFailure={arranged.model.usualFailure?.targetName ?? null}
                showRows={laid.rows.length > 1 && shownStages.length === 0}
                editing={edits.canvas}
                run={runLayer.canvas}
                onSelect={(id) => {
                  if (compact) return

                  if (id && isStageCard(id)) stageActions.collapse(id.slice("stage:".length), false)
                  else setSelected(id)
                }}
                onPick={setPicked}
                onPickLine={setPickedLine}
                onLineClick={openLine}
                onReady={onReady}
                onZoom={zoomStore.set}
              />
            </ReactFlowProvider>
          )}
          {edits.question ? <FlowQuestion {...edits.question} /> : null}
          {runLayer.card ? <RunCard key={runLayer.card.key} {...runLayer.card.content} /> : null}
          {editing && arranged && arranged.model.stepCount === 0 && <StartHere />}

          {arranged?.model.usualFailure && !compact && (
            <FailPanel
              failure={arranged.model.usualFailure}
              hiddenExits={arranged.model.hiddenExits}
              showAll={showAll}
            />
          )}

          {props.overlay}

          <Legend />

          {devNumbers && (
            <LayoutNumbers
              metrics={devNumbers}
              right={selected && !details ? DRAWER_WIDTH + 12 : undefined}
              room={roomKey && roomKey !== "placed" && room ? room : null}
              stages={shownStages.length}
              collapsed={collapsedNow.size}
              rows={arranged.laid.rows.length}
              fitZoom={fitZoom}
            />
          )}

          {shown && arranged && !details && readsInDrawer && (
            <Drawer
              stepId={shown}
              spec={spec}
              model={arranged.model}
              vocabulary={vocabulary}
              onClose={() => setSelected(null)}
              onSelect={openStep}
            />
          )}
        </div>
        {shown && arranged && details && (
          <div className="flow-side" data-testid="flow-side" data-step={shown}>
            <SideColumn
              stepId={shown}
              spec={spec}
              model={arranged.model}
              vocabulary={vocabulary}
              edits={edits.drawer}
              onSelect={openStep}
              details={details}
            />
          </div>
        )}
      </div>
    </section>
  )
}

/** The side column: the node editor panel with the canvas's facts about the step composed in. */
function SideColumn(props: {
  stepId: string
  spec: JsonObject
  model: FlowModel
  vocabulary: StoryVocabulary
  edits: DrawerEdits | null | undefined
  onSelect: (stepId: string) => void
  details: (stepId: string, side: SideExtras) => ReactNode
}) {
  const { stepId, spec, model, vocabulary, edits, onSelect, details } = props

  return details(stepId, sideOf({ stepId, spec, model, vocabulary, edits, onSelect }))
}
