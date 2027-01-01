/**
 * The canvas: React Flow as a plain map. Nodes are small shapes with their name underneath;
 * lines are drawn from the layout's own geometry (layout.ts, positions.ts), so what the metrics
 * measure is exactly what is on screen.
 *
 * Read-only unless `editable`. Editing, the canvas only reports gestures; the flow
 * canvas turns them into document edits:
 * - steps and single endings can be dragged (several at once after Shift-click or a Shift-drag
 *   box); the drop reports the new positions;
 * - each drawn line starts at its own output handle: dragging it to another step moves that
 *   line (every exit it carries) there (reconnect). The far end sits under the step it enters, so
 *   the line is picked up at its start, as n8n does;
 * - the "+" handle on a step starts a new connection from one of its exits; dropped on a step
 *   it connects there, dropped on empty canvas it asks what happens next;
 * - a line can be selected (click) so Delete removes it;
 * - a node type dragged from the palette is dropped at the pointer.
 *
 * Stages (`StageNodes.tsx`): frames behind the steps, collapsed stages as cards, and the
 * stage view's tiles over everything when zoomed out.
 *
 * Marks: a shown path lights its steps and lines and dims the rest (`runNodes`,
 * `runEdges`); a diff marks steps and lines added, removed or changed (`diff`, `marks.ts`); the
 * steps a search finds are ringed (`matches`). A step with findings from the last
 * validation (in the same highlight) carries a problem badge, and the start is marked ▶.
 *
 * A test chat's run: its steps carry a badge and report hovers and clicks, so the flow
 * canvas can show what they received and produced; a reused flow the run went into opens in a
 * frame below its step (`inside`), drawn from its own layout over the rest.
 */
import {
  Background,
  EdgeLabelRenderer,
  Handle,
  Position,
  ReactFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type EdgeProps,
  type FinalConnectionState,
  type Node,
  type NodeChange,
  type NodeProps,
  type ReactFlowInstance,
} from "@xyflow/react"
import {
  memo,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type DragEvent,
  type SetStateAction,
} from "react"

import type { Point, CoverageState, CanvasHighlight } from "@/entities/flow"
import { markWords, type RunMark } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { textKeys } from "@/shared/lib/text-keys"

import {
  drawnElements,
  INSIDE_Z,
  NEW_EXIT_HANDLE,
  type CanvasEditing,
  type CanvasRun,
  type CanvasStages,
  type InsideData,
  type LineData,
  type RowData,
  type RunStep,
  type StepData,
} from "../model/drawn-elements"
import { GROUP_LABEL } from "../model/flow-model"
import { forwardCurve, underCurve, type Laid, type Placed, type Routed } from "../model/layout"
import type { DiffMark } from "../model/marks"
import { Icon, iconKey } from "./icons"
import { FrameNode, StageCardNode, TileNode } from "./StageNodes"
import { MAX_ZOOM, MIN_ZOOM, useNotchZoom } from "./use-notch-zoom"

/** The drag type a palette item carries (its value is the node type). */
export const PALETTE_MIME = "application/x-flow-node-type"

/** Zoomed out, a name drops the kind its icon already shows ("Ask: ", "Reply: ", "Finish: "). */
function shortName(name: string): string {
  const bare = name.replace(/^(Ask|Reply|Tell|Finish|Look up|Do|Decide):\s*/i, "")

  return bare.charAt(0).toUpperCase() + bare.slice(1)
}

function FailBadge({
  placed,
  usualFailure,
  onRun,
}: {
  placed: Placed
  usualFailure: string | null
  onRun: boolean
}) {
  const badge = placed.node.failBadge

  if (!badge) return null

  const usual = badge.targetName === usualFailure

  return (
    <div
      className={`fail-badge${onRun ? " on-run" : ""}`}
      style={{ left: placed.shape.x + placed.shape.w - 12, top: -9 }}
    >
      <span className="fail-dot">!</span>
      {!usual && <span className="fail-to">→ {badge.targetName}</span>}
      <div className="tip">
        <div className="tip-title">On failure → {badge.targetName}</div>
        {textKeys(badge.items, (item) => `${item.words}→${item.targetName}`).map(([key, item]) => (
          <div key={key} className="tip-row">
            <span>{item.words}</span>
            <span className="tip-arrow">→</span>
            <span>{item.targetName}</span>
          </div>
        ))}
        <div className="tip-foot">
          Not drawn on the canvas. Turn on “Show all exits” to draw them, or change them in the
          step’s details.
        </div>
      </div>
    </div>
  )
}

/** The kind's colour class (flow.css `.g-*`): failure and handoff steps have their own. */
function toneOf(n: Placed["node"]): string {
  if (n.type === "FAIL") return "fail"

  if (n.type === "HANDOFF") return "person"

  return n.group
}

/** A step's icon size by kind: a step's is largest, an ending's smaller, a marker's smallest. */
function iconSizeOf(kind: Placed["node"]["kind"]): number {
  if (kind === "step") return 26

  if (kind === "end") return 18

  return 11
}

/** The tooltip's diff line: what happened to the step, and what changed. */
function diffLine(diff: DiffMark | null, changes: readonly string[]): string {
  if (!diff) return ""

  const changed = changes.length ? `: ${changes.join(", ")}` : ""

  return `\n${DIFF_WORDS[diff]}${changed}`
}

const StepNode = memo(function StepNode({ data }: NodeProps<Node<StepData>>) {
  const { placed, mark, selected, editable, broken, diff, match, problems, start, run } = data
  const n = placed.node
  const round = n.kind !== "step"
  const cls = [
    "fnode",
    `k-${n.kind}`,
    `g-${toneOf(n)}`,
    mark === "run" ? "is-run" : "",
    mark === "dim" ? "is-dim" : "",
    selected ? "is-selected" : "",
    n.spine ? "is-spine" : "",
    editable ? "is-editable" : "",
    broken?.length ? "is-broken" : "",
    diff ? `is-${diff}` : "",
    match ? "is-match" : "",
    start ? "is-start" : "",
    problems ? `has-problems is-${problems.kind}` : "",
    run ? `has-run run-${run.state}` : "",
  ].join(" ")
  const iconSize = iconSizeOf(n.kind)
  const brokenText = broken?.length
    ? `\n${broken.length} way(s) out lead nowhere since a step was deleted`
    : ""
  const diffText = diffLine(diff, data.changes)
  const startText = start ? "\nWhere the conversation starts" : ""
  const title = `${n.kind === "jump" ? `Continues at “${n.name}”` : `${GROUP_LABEL[n.group]}: ${n.name}`}${startText}${brokenText}${diffText}`

  return (
    <div
      className={cls}
      style={{ width: placed.w, height: placed.h }}
      title={run ? undefined : title}
      data-step={n.stepId}
      data-run={run?.state}
      data-run-now={run?.now || undefined}
      data-host={data.host ?? undefined}
      data-broken={broken?.join(" ") || undefined}
      data-diff={diff ?? undefined}
      data-match={match || undefined}
      data-start={start || undefined}
    >
      <Handle
        type="target"
        position={Position.Left}
        id="in"
        style={{ left: placed.shape.x, top: placed.shape.h / 2 }}
        isConnectable={editable}
        isConnectableStart={false}
        isConnectableEnd={editable}
      />
      <div
        className={`shape${round ? " round" : ""}`}
        style={{
          left: placed.shape.x,
          top: placed.shape.y,
          width: placed.shape.w,
          height: placed.shape.h,
        }}
      >
        <Icon name={iconKey({ type: n.type, group: n.group, kind: n.kind })} size={iconSize} />
        {mark === "run" && n.kind === "step" && !run && <span className="run-check">✓</span>}
        {run?.now && <span className="run-now" />}
        {run && (
          <span
            className={`run-badge is-${run.state}`}
            data-testid="run-badge"
            aria-label={markWords(run)}
          >
            {RUN_BADGE[run.state]}
            {run.count > 1 ? ` ×${run.count}` : ""}
          </span>
        )}
        {broken?.length ? <span className="broken-dot">!</span> : null}
        {problems && (
          <span
            className={`problem-badge is-${problems.kind}`}
            data-testid="node-problems"
            title={[...problems.messages, "Click to open this step and fix it."].join("\n")}
          >
            {problems.count}
          </span>
        )}
        {diff && n.kind !== "jump" && (
          <span className={`diff-dot is-${diff}`} aria-label={DIFF_WORDS[diff]}>
            {DIFF_SYMBOL[diff]}
          </span>
        )}
      </div>
      {placed.outputs.map((o) => (
        <Handle
          key={o.edgeId}
          type="source"
          position={Position.Right}
          id={o.edgeId}
          style={{ left: placed.shape.x + placed.shape.w, top: o.dy }}
          isConnectable={editable}
          isConnectableStart={editable}
          isConnectableEnd={false}
          title={editable ? "Drag to send this line to another step" : undefined}
        />
      ))}
      {editable && data.canExit && (
        <Handle
          type="source"
          position={Position.Bottom}
          id={NEW_EXIT_HANDLE}
          className="new-exit"
          style={{ left: placed.shape.x + placed.shape.w, top: placed.shape.h }}
          isConnectable
          isConnectableStart
          isConnectableEnd={false}
          title="Drag to connect a way out of this step, or drop on empty canvas to add the next step"
          aria-label={`Connect a way out of ${n.name}`}
        >
          +
        </Handle>
      )}
      {data.onInside && (
        <button
          type="button"
          className="run-inside-toggle nodrag nopan"
          data-testid="run-inside-toggle"
          aria-expanded={data.insideOpen}
          style={{ left: placed.shape.x - 6, top: placed.shape.h - 9 }}
          onClick={(event) => {
            event.stopPropagation()
            defined(data.onInside, "data.onInside")()
          }}
        >
          {data.insideOpen ? "▾ inside" : "▸ inside"}
        </button>
      )}
      {start && (
        <span
          className="start-mark"
          aria-label="Start"
          style={{ left: placed.shape.x - 14, top: placed.shape.h / 2 - 8 }}
        >
          ▶
        </span>
      )}
      <div className="name" style={{ top: placed.shape.h + 4, width: placed.nameW }}>
        <span className="full">{n.kind === "jump" ? `→ ${n.name}` : n.name}</span>
        <span className="short">
          {n.kind === "jump" ? `→ ${shortName(n.name)}` : shortName(n.name)}
        </span>
      </div>
      {n.loopBadges.length > 0 && (
        <div
          className="loop-badge"
          style={{ left: placed.shape.x + placed.shape.w - 6, top: placed.shape.h - 8 }}
          title={n.loopBadges.map((t) => `↺ back to ${t}`).join("\n")}
        >
          ↺ back to {n.loopBadges[0]}
          {n.loopBadges.length > 1 ? ` +${n.loopBadges.length - 1}` : ""}
        </div>
      )}
      <FailBadge placed={placed} usualFailure={data.usualFailure} onRun={data.failOnRun} />
    </div>
  )
})

/** A run badge's symbol for each state of the step. */
const RUN_BADGE = {
  done: "✓",
  failed: "!",
  asked: "?",
  waiting: "…",
  inside: "…",
} satisfies Record<RunMark["state"], string>

/** The frame of a reused flow opened in place. */
function InsideNode({ data }: NodeProps<Node<InsideData>>) {
  return (
    <div className="inside-frame" data-testid="inside-frame">
      <header>
        <strong>{data.title}</strong>
        <button
          type="button"
          aria-label="Close this flow"
          className="nodrag nopan"
          onClick={data.onClose}
        >
          ×
        </button>
      </header>
    </div>
  )
}

function RowNode({ data }: NodeProps<Node<RowData>>) {
  return (
    <div className="row-box" style={{ width: data.w, height: data.h }}>
      <div className="row-title">{data.title}</div>
    </div>
  )
}

interface LinePathInput {
  routed: Routed
  live: boolean
  p: { sx: number; sy: number; tx: number; ty: number }
}

/**
 * A line's path: the layout's, or (while an end is dragged) one drawn from the ends as they are
 * now.
 */
function linePath({ routed, live, p }: LinePathInput): string {
  if (!live) return routed.path

  if (p.tx >= p.sx) return forwardCurve({ sx: p.sx, sy: p.sy, tx: p.tx, ty: p.ty }).path

  return underCurve({ sx: p.sx, sy: p.sy, tx: p.tx, ty: p.ty, floor: Math.max(p.sy, p.ty) + 60 })
    .path
}

/** A line's label: its words, and a loop's ↺ before them (alone when it has none). */
function lineLabel(e: Routed["edge"]): string | null {
  if (!e.loop) return e.label

  return e.label ? `↺ ${e.label}` : "↺"
}

function Line({ data, sourceX, sourceY, targetX, targetY }: EdgeProps<Edge<LineData>>) {
  const { routed, mark, live, chosen, diff, offset } = defined(data, "data")
  const e = routed.edge
  const moved = offset ? `translate(${offset.x} ${offset.y})` : undefined
  const cls = [
    "line",
    e.failure ? "is-failure" : "",
    e.loop ? "is-loop" : "",
    e.spine ? "is-spine" : "",
    routed.wrap ? "is-wrap" : "",
    mark === "run" ? "is-run" : "",
    mark === "dim" ? "is-dim" : "",
    chosen ? "is-chosen" : "",
    diff ? `is-${diff}` : "",
    defined(data, "data").coverage,
  ].join(" ")
  const label = lineLabel(e)
  const path = linePath({ routed, live, p: { sx: sourceX, sy: sourceY, tx: targetX, ty: targetY } })

  return (
    <>
      {/* A wide invisible stroke makes a thin line easy to click. */}
      <path className="line-hit" d={path} fill="none" transform={moved} />
      <path
        className={cls}
        d={path}
        transform={moved}
        fill="none"
        data-edges={e.stepEdges.join(" ") || undefined}
        data-diff={diff ?? undefined}
      />
      {label && routed.labelAt && !live && (
        <EdgeLabelRenderer>
          <div
            className={`edge-label ${routed.labelAlign}${e.failure ? " is-failure" : ""}${mark === "run" ? " is-run" : ""}${mark === "dim" ? " is-dim" : ""}`}
            style={{
              transform: `translate(${routed.labelAt.x + (offset?.x ?? 0)}px, ${routed.labelAt.y + (offset?.y ?? 0)}px) translate(${routed.labelAlign === "start" ? "0" : "-50%"}, -50%)`,
              zIndex: offset ? INSIDE_Z + 1 : undefined,
            }}
            title={e.label ?? "Goes back"}
          >
            {label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  )
}

const DIFF_WORDS = {
  added: "Added",
  removed: "Removed",
  changed: "Changed",
} satisfies Record<DiffMark, string>
const DIFF_SYMBOL = { added: "+", removed: "−", changed: "~" } satisfies Record<DiffMark, string>

const nodeTypes = {
  step: StepNode,
  row: RowNode,
  frame: FrameNode,
  stagecard: StageCardNode,
  tile: TileNode,
  inside: InsideNode,
}
const edgeTypes = { line: Line }

export interface CanvasProps {
  run?: CanvasRun | null
  coverage?: ReadonlyMap<string, CoverageState> | null
  laid: Laid
  stages: CanvasStages | null
  runNodes: ReadonlySet<string> | null
  runEdges: ReadonlySet<string> | null
  /** A diff's marks (the diff page), or null. */
  diff: CanvasHighlight | null
  /** Step ids the search found. */
  matches: ReadonlySet<string>
  /** The step the conversation starts at (marked ▶). */
  entry: string | null
  /** The step the drawer shows. */
  selected: string | null
  /** Canvas ids picked for a group action (Shift-click, Shift-drag); editing only. */
  picked: ReadonlySet<string>
  /** The line picked (click), so Delete removes it; editing only. */
  pickedLine: string | null
  usualFailure: string | null
  showRows: boolean
  editing: CanvasEditing | null
  onSelect: (stepId: string | null) => void
  onPick: Dispatch<SetStateAction<ReadonlySet<string>>>
  onPickLine: (lineId: string | null) => void
  /** A line was clicked (editing): the page may open its step at that way out. */
  onLineClick?: (lineId: string) => void
  onReady: (rf: ReactFlowInstance) => void
  onZoom: (zoom: number) => void
}

const MULTI_KEYS = ["Shift", "Meta", "Control"]
const NO_DRAG: ReadonlyMap<string, Point> = new Map()

function pointerOf(event: MouseEvent | TouchEvent): Point {
  if (!("changedTouches" in event)) return { x: event.clientX, y: event.clientY }

  const t = event.changedTouches[0]

  if (t) return { x: t.clientX, y: t.clientY }

  // A touch event has no clientX: NaN acts as that missing value did in the sums that follow.
  return { x: Number.NaN, y: Number.NaN }
}

/** The flow drawn as a React Flow map: read-only, or reporting edit gestures when `editing`. */
export function Canvas(props: CanvasProps) {
  const {
    laid,
    runNodes,
    runEdges,
    selected,
    usualFailure,
    showRows,
    editing,
    picked,
    pickedLine,
    stages,
  } = props
  const { diff, matches, entry } = props
  const run = props.run ?? null
  const running = runNodes !== null
  const editable = editing !== null
  const rf = useRef<ReactFlowInstance | null>(null)
  const wrapper = useRef<HTMLDivElement | null>(null)
  // Positions while a drag is under way; dropped once the next layout arrives.
  const [dragging, setDragging] = useState<{ of: Laid; at: ReadonlyMap<string, Point> } | null>(
    null,
  )
  const drag = dragging?.of === laid ? dragging.at : NO_DRAG
  const setDrag = (at: ReadonlyMap<string, Point>) => setDragging({ of: laid, at })

  const { nodes, edges } = useMemo(
    () =>
      drawnElements({
        laid,
        running,
        runNodes,
        runEdges,
        coverage: props.coverage,
        selected,
        usualFailure,
        showRows,
        editing,
        drag,
        picked,
        pickedLine,
        stages,
        diff,
        matches,
        entry,
        run,
      }),
    [
      laid,
      running,
      runNodes,
      runEdges,
      props.coverage,
      selected,
      usualFailure,
      showRows,
      editing,
      drag,
      picked,
      pickedLine,
      stages,
      diff,
      matches,
      entry,
      run,
    ],
  )

  useNotchZoom(wrapper, rf)

  const onNodesChange = (changes: NodeChange[]) => {
    if (!editing) return

    let moved: Map<string, Point> | null = null
    const picks = changes.filter((c) => c.type === "select")

    for (const c of changes) {
      if (c.type === "position" && c.position) {
        moved ??= new Map(drag)
        moved.set(c.id, c.position)
      }
    }

    if (moved) setDrag(moved)

    // Applied to the latest picks: React Flow may report them in several batches at once.
    if (picks.length)
      props.onPick((now) => {
        const next = new Set(now)

        for (const c of picks) {
          if (c.selected) next.add(c.id)
          else next.delete(c.id)
        }

        return next
      })
  }
  const onEdgesChange = (changes: EdgeChange[]) => {
    if (!editing) return

    for (const c of changes) {
      if (c.type !== "select") continue

      if (c.selected) props.onPickLine(c.id)
      else if (pickedLine === c.id) props.onPickLine(null)
    }
  }

  const nodeById = (id: string) => laid.nodes.get(id)
  const onConnectEnd = (event: MouseEvent | TouchEvent, state: FinalConnectionState) => {
    if (!editing || !state.fromNode || !state.fromHandle?.id || state.fromHandle.type !== "source")
      return

    const client = pointerOf(event)
    const box = wrapper.current?.getBoundingClientRect()
    const flow = rf.current?.screenToFlowPosition(client) ?? client
    let onto = state.toNode?.id ?? null

    // Not only the topmost: a row's or a stage's frame can lie over the step the line is dropped on.
    if (!onto || !nodeById(onto))
      onto =
        document
          .elementsFromPoint(client.x, client.y)
          .map((el) => el.closest(".react-flow__node")?.getAttribute("data-id"))
          .find((id) => id && nodeById(id)) ?? null

    if (onto === state.fromNode.id) return

    editing.onConnectDrop({
      from: state.fromNode.id,
      handle: state.fromHandle.id,
      onto,
      flow,
      screen: { x: client.x - (box?.left ?? 0), y: client.y - (box?.top ?? 0) },
    })
  }

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    if (!editing) return

    const type = event.dataTransfer.getData(PALETTE_MIME)

    if (!type) return

    event.preventDefault()
    const client = { x: event.clientX, y: event.clientY }
    const box = wrapper.current?.getBoundingClientRect()
    const flow = rf.current?.screenToFlowPosition(client) ?? client

    editing.onDropType({
      type,
      flow,
      screen: { x: client.x - (box?.left ?? 0), y: client.y - (box?.top ?? 0) },
    })
  }

  return (
    <div
      ref={wrapper}
      className="flow-pane"
      role="presentation"
      style={{ width: "100%", height: "100%" }}
      onDragOver={(e) => {
        if (editing && e.dataTransfer.types.includes(PALETTE_MIME)) {
          e.preventDefault()
          e.dataTransfer.dropEffect = "copy"
        }
      }}
      onDrop={onDrop}
      onKeyDown={(event) => {
        // Enter on a step of a shown run opens its card, as a click does.
        if (event.key !== "Enter" || !run || !(event.target instanceof Element)) return

        const id = event.target.classList.contains("react-flow__node")
          ? event.target.getAttribute("data-id")
          : null
        const node = nodes.find((n) => n.id === id)
        const ran = node ? runStepOf(node, event.target) : null

        if (ran) run.onPin(ran)
      }}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        minZoom={MIN_ZOOM}
        maxZoom={MAX_ZOOM}
        nodesDraggable={editable}
        nodesConnectable={editable}
        elementsSelectable={editable}
        edgesFocusable={editable}
        deleteKeyCode={null}
        selectionKeyCode="Shift"
        multiSelectionKeyCode={MULTI_KEYS}
        connectionRadius={28}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        // oxlint-disable-next-line max-params -- xyflow calls onNodeDragStop(event, node, nodes).
        onNodeDragStop={(_, _node, dragged) => {
          if (!editing) return

          const moved = new Map<string, Point>()

          for (const n of dragged) {
            const p = nodeById(n.id)

            if (
              p &&
              (p.node.kind === "step" || p.node.kind === "end") &&
              (n.position.x !== p.x || n.position.y !== p.y)
            )
              moved.set(p.node.stepId, n.position)
          }

          if (moved.size > 0) editing.onMoved(moved)
          else setDrag(new Map())
        }}
        onConnect={(_c: Connection) => undefined}
        onConnectEnd={onConnectEnd}
        onInit={(inst) => {
          rf.current = inst
          props.onReady(inst)
        }}
        onMove={(_, vp) => props.onZoom(vp.zoom)}
        onNodeMouseEnter={(event, node) => run?.onHover(runStepOf(node, event.currentTarget))}
        onNodeMouseLeave={() => run?.onHover(null)}
        onNodeClick={(event, node) => {
          if (!isStepNode(node)) return

          const p = node.data.placed
          const ran = runStepOf(node, event.currentTarget)

          if (run && ran) return run.onPin(ran)

          if (node.data.host !== null) return

          if (editing && (event.shiftKey || event.metaKey || event.ctrlKey)) return

          props.onSelect(p.node.stepId)
        }}
        onNodeContextMenu={(event, node) => {
          if (!editing || !isStepNode(node) || node.data.host !== null) return

          event.preventDefault()
          const box = wrapper.current?.getBoundingClientRect()

          editing.onNodeMenu(node.data.placed.node.stepId, {
            x: event.clientX - (box?.left ?? 0),
            y: event.clientY - (box?.top ?? 0),
          })
        }}
        onEdgeClick={(_, edge) => {
          if (!editing) return

          props.onPickLine(edge.id)
          props.onLineClick?.(edge.id)
        }}
        onPaneClick={() => {
          props.onSelect(null)

          if (editing) {
            props.onPick(new Set())
            props.onPickLine(null)
          }
        }}
      >
        <Background gap={20} size={1.2} color="#d9dde3" />
      </ReactFlow>
    </div>
  )
}

/** A drawn step: `drawnElements` builds every node of type "step" with `satisfies StepData`. */
function isStepNode(node: Node): node is Node<StepData, "step"> {
  return node.type === "step"
}

/** A step of a shown run, with its shape's box on screen; null for anything else. */
function runStepOf(node: Node, element: Element): RunStep | null {
  if (!isStepNode(node)) return null

  const { placed, run, host } = node.data

  if (!run) return null

  const { left, top, right, bottom } = (
    element.querySelector(".shape") ?? element
  ).getBoundingClientRect()

  return { stepId: placed.node.stepId, host, anchor: { left, top, right, bottom } }
}
