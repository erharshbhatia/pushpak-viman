/**
 * What the flow canvas draws, as React Flow nodes and edges: the lines from the layout's own
 * geometry, then the rows, the stage frames and the stage view's tiles, the steps and collapsed
 * stages' cards with their marks, and a reused flow opened in place over the rest. Pure, so the
 * drawing can be checked without React; `Canvas.tsx` memoises it and renders the node types.
 */
import type { Edge, Node } from "@xyflow/react"

import type { Point, CoverageState, CanvasHighlight, RunMark } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

import type { Laid, Placed, Routed } from "./layout"
import {
  coverageClass,
  diagnosisRouteClass,
  lineDiff,
  stepDiff,
  stepDiffMessages,
  stepFindings,
  type DiffMark,
  type StepFindings,
} from "./marks"
import type { Anchor } from "./run-card"
import { isStageCard, type StageTile } from "./stage-frames"
import type {
  CardData,
  FrameData,
  FrameView,
  StageActions,
  StageMark,
  TileData,
} from "./stage-nodes"

/** The id of a step's "+" handle (a new connection from one of its exits). */
export const NEW_EXIT_HANDLE = "new-exit"

/** A line or "+" dragged from a step and let go: where, and onto which drawn node. */
export interface ConnectDrop {
  /** Canvas id of the node the line starts at. */
  from: string
  /** The handle: a drawn line's id, or `NEW_EXIT_HANDLE`. */
  handle: string
  /** Canvas id of the node it was dropped on, or null for empty canvas. */
  onto: string | null
  /** The drop point, in flow coordinates and in pixels inside the canvas. */
  flow: Point
  screen: Point
}

/** What an editable canvas reports, and the editing facts it draws (broken exits, "+"). */
export interface CanvasEditing {
  /** Steps moved by hand: step id → top-left in flow coordinates. */
  onMoved: (positions: ReadonlyMap<string, Point>) => void
  onConnectDrop: (drop: ConnectDrop) => void
  /** A palette item dropped at `flow` (pixels `screen` inside the canvas). */
  onDropType: (drop: { type: string; flow: Point; screen: Point }) => void
  /** The steps a deletion left with exits leading nowhere. */
  broken: ReadonlyMap<string, readonly string[]>
  /** Steps that can start a new line ("+"), by step id. */
  canExit: (stepId: string) => boolean
  /** A step's menu asked for (right click), at `screen` pixels inside the canvas. */
  onNodeMenu: (stepId: string, screen: Point) => void
}

/** The stages drawn (frames, cards' problems, the stage view's tiles). */
export interface CanvasStages {
  frames: FrameView[]
  /** The stage view's tiles, when zoomed out far enough; else null. */
  tiles: StageTile[] | null
  zoom: number
  /** Findings on a stage's steps, for its card. */
  problemsOf: (stageId: string) => number
  /** Whether a shown run passes through a stage. */
  markOf: (stageId: string) => StageMark
  actions: StageActions
}

/** A reused flow opened in place: drawn in a frame whose top-left is `x`, `y`. */
export interface CanvasInside {
  host: string
  title: string
  laid: Laid
  x: number
  y: number
  width: number
  height: number
  /** Where the flow's own drawing starts (its 0, 0). */
  origin: Point
  marks: ReadonlyMap<string, RunMark>
  nodes: ReadonlySet<string>
  edges: ReadonlySet<string>
  entry: string | null
}

/** A shown test chat. */
export interface CanvasRun {
  marks: ReadonlyMap<string, RunMark>
  /** The SUBGRAPH steps whose reused flow the run went into. */
  hosts: ReadonlySet<string>
  openHost: string | null
  inside: CanvasInside | null
  onInside: (stepId: string | null) => void
  onHover: (step: RunStep | null) => void
  onPin: (step: RunStep) => void
}

/** A step of a shown run that was hovered or pinned, with its shape's box on screen. */
export interface RunStep {
  stepId: string
  host: string | null
  anchor: Anchor
}

export interface StepData extends Record<string, unknown> {
  placed: Placed
  mark: StageMark
  selected: boolean
  usualFailure: string | null
  failOnRun: boolean
  editable: boolean
  /** Whether the step has exits to start a new line from ("+"). */
  canExit: boolean
  /** Exits a deletion left leading nowhere (shown until they lead somewhere again). */
  broken: readonly string[] | null
  /** Added, removed or changed in a diff. */
  diff: DiffMark | null
  /** What changed, for the tooltip. */
  changes: readonly string[]
  /** Found by the search. */
  match: boolean
  /** The last validation's findings on this step (a badge; a click opens the step). */
  problems: StepFindings | null
  /** Where the conversation starts. */
  start: boolean
  /** What a shown test chat did here. */
  run: RunMark | null
  /** The SUBGRAPH step of the frame the step is drawn in, or null on the canvas itself. */
  host: string | null
  /** A reused flow the run went into: open or close it in place. */
  onInside: (() => void) | null
  insideOpen: boolean
}

/** What an opened flow's frame carries: its title and its close button. */
export interface InsideData extends Record<string, unknown> {
  title: string
  onClose: () => void
}

/** What a row's box carries (the layout's rows, drawn on request). */
export interface RowData extends Record<string, unknown> {
  title: string
  w: number
  h: number
}

export interface LineData extends Record<string, unknown> {
  coverage: string
  routed: Routed
  mark: StageMark
  /** An end is being dragged: draw from where the handles are now, not from the layout. */
  live: boolean
  chosen: boolean
  diff: DiffMark | null
  /** Drawn in an opened flow's frame: where its drawing starts, over the rest. */
  offset: Point | null
}

/** Everything the drawing depends on: the canvas's props, its drag and whether a path shows. */
export interface DrawnInput {
  laid: Laid
  running: boolean
  runNodes: ReadonlySet<string> | null
  runEdges: ReadonlySet<string> | null
  coverage: ReadonlyMap<string, CoverageState> | null | undefined
  selected: string | null
  usualFailure: string | null
  showRows: boolean
  editing: CanvasEditing | null
  /** Positions while a drag is under way (by canvas id). */
  drag: ReadonlyMap<string, Point>
  picked: ReadonlySet<string>
  pickedLine: string | null
  stages: CanvasStages | null
  diff: CanvasHighlight | null
  matches: ReadonlySet<string>
  entry: string | null
  run: CanvasRun | null
}

export interface DrawnElements {
  nodes: Node[]
  edges: Edge[]
}

/** A stage frame's layer: over the lines (zIndex 1 and 2), under the steps (3). */
const FRAME_Z = 3

/** An opened flow's frame, over the canvas it belongs to; its lines and steps come above it. */
export const INSIDE_Z = 30

/** The main path's lines, and what they tell the steps: which are lit, which a line leaves. */
interface DrawnLines {
  edges: Edge[]
  /** Targets of lines on the run (a repeated ending or a jump is on the run through them). */
  lit: Set<string>
  /** Where a line on the run starts: a step whose way out is on the run did not fail there. */
  runSources: Set<string>
}

/** The canvas's nodes and edges, in drawing order. */
export function drawnElements(input: DrawnInput): DrawnElements {
  const { edges, lit, runSources } = lineEdges(input)
  const nodes: Node[] = [
    ...rowNodes(input),
    ...frameNodes(input.stages),
    ...tileNodes(input.stages),
    ...stepNodes({ input, lit, runSources }),
  ]
  const { run } = input

  if (run?.inside)
    drawInside({ inside: run.inside, onClose: () => run.onInside(null), nodes, edges })

  return { nodes, edges }
}

interface PathMarkInput {
  running: boolean
  on: boolean
}

/** On a shown path, a thing on it is "run" and the rest "dim"; with no path, "none". */
function pathMark({ running, on }: PathMarkInput): StageMark {
  if (!running) return "none"

  return on ? "run" : "dim"
}

function lineEdges(input: DrawnInput): DrawnLines {
  const { laid, running, runEdges, drag, pickedLine, diff, coverage, editing } = input
  const editable = editing !== null
  const edgeMark = (r: Routed): StageMark => {
    if (!running) return "none"

    return r.edge.stepEdges.some((id) => defined(runEdges, "runEdges").has(id)) ? "run" : "dim"
  }
  const lit = new Set<string>()
  const runSources = new Set<string>()
  const edges = laid.edges.map((r): Edge => {
    const mark = edgeMark(r)

    if (mark === "run") {
      lit.add(r.edge.target)
      runSources.add(r.edge.source)
    }

    return {
      id: r.edge.id,
      source: r.edge.source,
      target: r.edge.target,
      sourceHandle: r.edge.id,
      targetHandle: "in",
      type: "line",
      data: {
        routed: r,
        mark,
        live: drag.has(r.edge.source) || drag.has(r.edge.target),
        chosen: pickedLine === r.edge.id,
        diff: lineDiff(diff, r.edge.stepEdges),
        offset: null,
        coverage: `${coverage ? coverageClass(coverage, r.edge.stepEdges) : ""} ${diagnosisRouteClass(diff?.diagnosisRoute, r.edge.stepEdges)}`,
      } satisfies LineData,
      // A line out of a collapsed stage's card stands for several steps' exits: open it to edit.
      selectable: editable && !isStageCard(r.edge.source),
      selected: pickedLine === r.edge.id,
      focusable: editable && !isStageCard(r.edge.source),
      reconnectable: false,
      ariaLabel: editable ? `Line ${r.edge.label ?? ""}`.trim() : undefined,
      zIndex: mark === "run" ? 2 : 1,
    }
  })

  return { edges, lit, runSources }
}

function rowNodes({ laid, showRows }: DrawnInput): Node[] {
  if (!showRows) return []

  return laid.rows.map((row, i) => ({
    id: `row:${i}`,
    type: "row",
    position: { x: row.x, y: row.y },
    data: { title: row.title, w: row.w, h: row.h } satisfies RowData,
    width: row.w,
    height: row.h,
    draggable: false,
    selectable: false,
    focusable: false,
    zIndex: -1,
  }))
}

function frameNodes(stages: CanvasStages | null): Node[] {
  if (!stages) return []

  return stages.frames.map((view) => ({
    id: `frame:${view.frame.stageId}:${view.frame.part}`,
    type: "frame",
    position: { x: view.frame.x, y: view.frame.y },
    data: { view, actions: stages.actions } satisfies FrameData,
    width: view.frame.width,
    height: view.frame.height,
    draggable: false,
    selectable: false,
    focusable: false,
    // Only the name bar takes the pointer: the canvas pans and box-selects through the frame.
    style: { pointerEvents: "none" },
    // Above the lines (1, 2) so a line never covers the open/close toggle, and below the steps
    // (3, drawn after the frames, so they win a tie): the frame's tint is see-through.
    zIndex: FRAME_Z,
  }))
}

function tileNodes(stages: CanvasStages | null): Node[] {
  if (!stages?.tiles) return []

  return stages.tiles.map((tile, i) => ({
    // A wrapped stage has a tile per frame: the index keeps their ids apart.
    id: `tile:${tile.stageId ?? "endings"}:${i}`,
    type: "tile",
    position: { x: tile.x, y: tile.y },
    data: {
      tile,
      zoom: stages.zoom,
      mark: tile.stageId ? stages.markOf(tile.stageId) : "none",
      actions: stages.actions,
    } satisfies TileData,
    width: tile.width,
    height: tile.height,
    draggable: false,
    selectable: false,
    focusable: false,
    zIndex: 20,
  }))
}

interface StepNodesInput {
  input: DrawnInput
  lit: ReadonlySet<string>
  runSources: ReadonlySet<string>
}

/** The laid-out nodes in order: a collapsed stage as its card, everything else as a step. */
function stepNodes({ input, lit, runSources }: StepNodesInput): Node[] {
  const { laid, stages } = input
  const nodes: Node[] = []

  for (const p of laid.nodes.values()) {
    if (p.node.kind === "stage" && p.node.card && stages)
      nodes.push(cardNode({ p, runNodes: input.runNodes, stages }))
    else nodes.push(stepNode({ p, input, lit, runSources }))
  }

  return nodes
}

function cardNode({
  p,
  runNodes,
  stages,
}: {
  p: Placed
  runNodes: DrawnInput["runNodes"]
  stages: CanvasStages
}): Node {
  const card = defined(p.node.card, "p.node.card")
  const on = runNodes !== null && card.steps.some((id) => runNodes.has(id))

  return {
    id: p.node.id,
    type: "stagecard",
    position: { x: p.x, y: p.y },
    data: {
      placed: p,
      problems: stages.problemsOf(card.stageId),
      mark: pathMark({ running: runNodes !== null, on }),
      actions: stages.actions,
    } satisfies CardData,
    width: p.w,
    height: p.h,
    draggable: false,
    selectable: false,
    connectable: false,
    zIndex: 3,
  }
}

interface OnPathInput {
  n: Placed["node"]
  runNodes: ReadonlySet<string> | null
  lit: ReadonlySet<string>
}

/** Whether a shown path reaches a node: a repeated ending or a jump through the line into it. */
function onPath({ n, runNodes, lit }: OnPathInput): boolean {
  if (runNodes === null) return false

  if (n.kind === "marker" || n.kind === "jump") return lit.has(n.id)

  return runNodes.has(n.stepId)
}

interface StepNodeInput {
  p: Placed
  input: DrawnInput
  lit: ReadonlySet<string>
  runSources: ReadonlySet<string>
}

function stepNode({ p, input, lit, runSources }: StepNodeInput): Node {
  const { running, runNodes, selected, usualFailure, editing, drag, picked } = input
  const { diff, matches, entry, run } = input
  const n = p.node
  const editable = editing !== null
  const onRun = onPath({ n, runNodes, lit })
  const failOnRun =
    runNodes !== null && !!n.failBadge && runNodes.has(n.stepId) && !runSources.has(n.id)
  const movable = editable && (n.kind === "step" || n.kind === "end")

  return {
    id: n.id,
    type: "step",
    position: drag.get(n.id) ?? { x: p.x, y: p.y },
    data: {
      placed: p,
      mark: pathMark({ running, on: onRun }),
      selected: selected === n.stepId && n.kind === "step",
      usualFailure,
      failOnRun,
      editable,
      canExit: editable && n.kind === "step" && (editing?.canExit(n.stepId) ?? false),
      // An ending with ways out of its own (a handoff that may come back) is marked too.
      broken:
        n.kind === "step" || n.kind === "end" ? (editing?.broken.get(n.stepId) ?? null) : null,
      diff: n.kind === "jump" ? null : stepDiff(diff, n.stepId),
      changes: n.kind === "jump" ? [] : stepDiffMessages(diff, n.stepId),
      match: n.kind !== "jump" && matches.has(n.stepId),
      problems: n.kind === "step" || n.kind === "end" ? stepFindings(diff, n.stepId) : null,
      start: n.kind === "step" && n.stepId === entry,
      run: onRun && n.kind !== "jump" ? (run?.marks.get(n.stepId) ?? null) : null,
      host: null,
      onInside:
        run && n.kind === "step" && run.hosts.has(n.stepId)
          ? () => run.onInside(run.openHost === n.stepId ? null : n.stepId)
          : null,
      insideOpen: run?.openHost === n.stepId,
    } satisfies StepData,
    width: p.w,
    height: p.h,
    draggable: movable,
    selectable: editable && n.kind !== "jump",
    selected: picked.has(n.id),
    connectable: editable,
    zIndex: 3,
  }
}

interface DrawInsideInput {
  inside: CanvasInside
  onClose: () => void
  nodes: Node[]
  edges: Edge[]
}

/** An opened flow's frame, lines and steps, from its own layout, over the canvas. */
function drawInside({ inside, onClose, nodes, edges }: DrawInsideInput): void {
  const id = (own: string) => `inside:${inside.host}:${own}`
  const lit = new Set<string>()

  for (const routed of inside.laid.edges) {
    const mark: StageMark = routed.edge.stepEdges.some((e) => inside.edges.has(e)) ? "run" : "dim"

    if (mark === "run") lit.add(routed.edge.target)

    edges.push({
      id: id(routed.edge.id),
      source: id(routed.edge.source),
      target: id(routed.edge.target),
      sourceHandle: routed.edge.id,
      targetHandle: "in",
      type: "line",
      data: {
        routed,
        mark,
        live: false,
        chosen: false,
        diff: null,
        coverage: "",
        offset: inside.origin,
      } satisfies LineData,
      selectable: false,
      focusable: false,
      reconnectable: false,
      zIndex: INSIDE_Z + 1,
    })
  }

  nodes.push({
    id: id("frame"),
    type: "inside",
    position: { x: inside.x, y: inside.y },
    data: { title: inside.title, onClose } satisfies InsideData,
    width: inside.width,
    height: inside.height,
    draggable: false,
    selectable: false,
    focusable: false,
    zIndex: INSIDE_Z,
  })

  for (const placed of inside.laid.nodes.values()) {
    const n = placed.node
    const on = n.kind === "marker" || n.kind === "jump" ? lit.has(n.id) : inside.nodes.has(n.stepId)

    nodes.push({
      id: id(n.id),
      type: "step",
      position: { x: inside.origin.x + placed.x, y: inside.origin.y + placed.y },
      data: {
        placed,
        mark: on ? "run" : "dim",
        selected: false,
        usualFailure: null,
        failOnRun: false,
        editable: false,
        canExit: false,
        broken: null,
        diff: null,
        changes: [],
        match: false,
        problems: null,
        start: n.kind === "step" && n.stepId === inside.entry,
        run: on && n.kind !== "jump" ? (inside.marks.get(n.stepId) ?? null) : null,
        host: inside.host,
        onInside: null,
        insideOpen: false,
      } satisfies StepData,
      width: placed.w,
      height: placed.h,
      draggable: false,
      selectable: false,
      connectable: false,
      zIndex: INSIDE_Z + 2,
    })
  }
}
