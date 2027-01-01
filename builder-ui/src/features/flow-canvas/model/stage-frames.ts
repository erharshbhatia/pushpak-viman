/**
 * Stages on the flow canvas: which stage each drawn node
 * belongs to, the frame round each expanded stage, a collapsed stage drawn as one card, and the
 * zoomed-out stage view. Pure; the stages themselves (suggestion, saved ones, edits) are
 * `entities/flow/model/stages.ts`, stored in `layout.stages` only
 * (`features/flow-canvas/model/flow-stages.ts`).
 *
 * - **Membership.** A step is in its stage. A repeated ending or a jump marker sits next to the
 *   step it belongs to, so it is in that step's stage; a single ending is in the stage of the
 *   steps that lead to it when they are all in one. A stage card is its own stage.
 * - **Frames** are the bounding box of a stage's drawn nodes where they are drawn now, plus
 *   padding and a name bar, so they follow the automatic layout (rows by stage) and hand
 *   placement alike. A long stage the automatic layout wraps over several rows has a frame per
 *   row ("continued"). A step dropped inside another stage's frame moves to that stage.
 * - **Collapsed** (a view, never an edit): the stage's steps, and the markers and endings that are
 *   theirs, are left out of the model and one card stands for them. A line from a hidden step
 *   leaves the card, a line into one enters the card; lines inside the stage go. An ending the
 *   stage leads to becomes a marker next to the card. The card lists its ways out.
 * - Fewer than two stages: no frames, no cards (a small flow is one stage, "All steps").
 */
import { stageIndex, stageSummary, type Stage } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

import type { FlowEdge, FlowModel, FlowNode } from "./flow-model"
import { FRAME_HEADER, FRAME_PAD, type Laid, type Placed } from "./layout"
import { ownerOf } from "./positions"

/** A collapsed stage's card id on the canvas. */
export const stageCardId = (stageId: string) => `stage:${stageId}`
export const isStageCard = (id: string) => id.startsWith("stage:")

/** Below this zoom the canvas shows the stage view (one tile per stage). */
export const STAGE_VIEW_ZOOM = 0.3
/** At most this many ways out are named on a stage card; the rest are "+N more". */
export const CARD_EXITS_SHOWN = 2

/** Whether a flow is drawn with stages at all: two or more. */
export const showsStages = (stages: readonly Stage[]): boolean => stages.length >= 2

export interface Rect {
  x: number
  y: number
  width: number
  height: number
}

/** The frame round an expanded stage's nodes (one per row when the stage wraps). */
export interface FlowFrame extends Rect {
  stageId: string
  /** Which of the stage's frames this is (0 first): a long stage wraps over several rows. */
  part: number
  parts: number
}

/**
 * Where a drawn node comes in reading order: its row first (a long stage wraps over rows), then
 * left to right, then top to bottom. "Start a new stage at" lists and splits by it (by x
 * alone, a step on a stage's second row came before the first row's).
 */
export function readingOrder(p: Placed): number {
  return p.node.stage * 1e9 + p.x * 1e4 + p.y
}

/** Step id → its stage's id. */
export function stageOfStep(model: Pick<FlowModel, "flowStages">): Map<string, string> {
  return stageIndex(model.flowStages)
}

interface StageOfNodeInput {
  node: FlowNode
  model: Pick<FlowModel, "edges">
  byStep: ReadonlyMap<string, string>
}

/** The stage a drawn node belongs to (see the module note), or null. */
export function stageOfNode({ node, model, byStep }: StageOfNodeInput): string | null {
  if (node.kind === "stage") return node.card?.stageId ?? null

  if (node.kind === "step") return byStep.get(node.stepId) ?? null

  if (node.kind === "marker" || node.kind === "jump") {
    const owner = ownerOf(node.id)

    if (owner === null) return null

    if (isStageCard(owner)) return owner.slice("stage:".length)

    return byStep.get(owner) ?? null
  }

  const from = new Set(
    model.edges.flatMap((e) => (e.target === node.id ? [byStep.get(e.source) ?? null] : [])),
  )

  return from.size === 1 ? ([...from][0] ?? null) : null
}

interface HiddenInInput {
  stepId: string
  stages: readonly Stage[]
  collapsed: ReadonlySet<string>
}

/** The collapsed stage a step is hidden in, or null when it is drawn. */
export function hiddenIn({ stepId, stages, collapsed }: HiddenInInput): string | null {
  if (!showsStages(stages)) return null

  const stage = stages.find((s) => s.nodes.includes(stepId))

  return stage && collapsed.has(stage.id) ? stage.id : null
}

/** `collapsed` without the stages that no longer exist (kept across edits, as a view). */
export function keepCollapsed(
  collapsed: ReadonlySet<string>,
  stages: readonly Stage[],
): Set<string> {
  if (!showsStages(stages)) return new Set()

  const ids = new Set(stages.map((s) => s.id))

  return new Set([...collapsed].filter((id) => ids.has(id)))
}

function bbox(rects: readonly Rect[]): Rect {
  const x = Math.min(...rects.map((r) => r.x))
  const y = Math.min(...rects.map((r) => r.y))

  return {
    x,
    y,
    width: Math.max(...rects.map((r) => r.x + r.width)) - x,
    height: Math.max(...rects.map((r) => r.y + r.height)) - y,
  }
}

const rectOf = (p: Placed): Rect => ({ x: p.x, y: p.y, width: p.w, height: p.h })

/** The frame round each expanded stage, from where its nodes are drawn now. */
export function stageFrames(laid: Laid, model: FlowModel): FlowFrame[] {
  if (!showsStages(model.flowStages)) return []

  const byStep = stageOfStep(model)
  // A collapsed stage is a card (with its markers): no frame.
  const closed = new Set(
    [...laid.nodes.values()].flatMap((p) => (p.node.card ? [p.node.card.stageId] : [])),
  )
  // By stage, then by the row it is drawn in (a part per row).
  const members = new Map<string, Map<number, Rect[]>>()

  for (const p of laid.nodes.values()) {
    const s = stageOfNode({ node: p.node, model, byStep })

    if (s === null || closed.has(s)) continue

    const rows = members.get(s) ?? new Map<number, Rect[]>()
    const rects = rows.get(p.node.stage)

    if (rects) rects.push(rectOf(p))
    else rows.set(p.node.stage, [rectOf(p)])

    members.set(s, rows)
  }

  const frames: FlowFrame[] = []

  for (const s of model.flowStages) {
    const rows = members.get(s.id)

    if (!rows) continue

    const parts = [...rows.entries()].toSorted(([a], [b]) => a - b).map(([, rects]) => bbox(rects))

    parts.forEach((b, part) =>
      frames.push({
        stageId: s.id,
        part,
        parts: parts.length,
        x: b.x - FRAME_PAD,
        y: b.y - FRAME_PAD - FRAME_HEADER,
        width: b.width + 2 * FRAME_PAD,
        height: b.height + 2 * FRAME_PAD + FRAME_HEADER,
      }),
    )
  }

  return frames
}

interface StageAtDropInput {
  frames: readonly FlowFrame[]
  box: Rect
  own: string | null
}

/**
 * The stage a step dropped with its box at `box` lands in: the frame its centre is inside, when
 * that is not its own stage's (the smallest one when frames overlap). Null: it stays where it is.
 */
export function stageAtDrop({ frames, box, own }: StageAtDropInput): string | null {
  const cx = box.x + box.width / 2
  const cy = box.y + box.height / 2
  const inside = frames.filter(
    (f) => cx > f.x && cx < f.x + f.width && cy > f.y && cy < f.y + f.height,
  )

  if (inside.some((f) => f.stageId === own)) return null

  const hit = inside.toSorted((a, b) => a.width * a.height - b.width * b.height)[0]

  return hit?.stageId ?? null
}

/** Every frame of one stage together (it may wrap over rows), or null when it has none. */
export function stageBounds(frames: readonly FlowFrame[], stageId: string): Rect | null {
  const own = frames.filter((f) => f.stageId === stageId)

  return own.length ? bbox(own) : null
}

/** The drawing's bounds with the frames in (Fit frames the frames' name bars too). */
export function boundsWith(laid: Laid, frames: readonly Rect[]): Rect {
  const own: Rect = { x: laid.x0, y: laid.y0, width: laid.width, height: laid.height }

  return frames.length ? bbox([own, ...frames]) : own
}

/** The collapsed stages of a model, and how its drawn nodes and steps map onto them. */
interface CollapseView {
  byStep: Map<string, string>
  /** The collapsed stages that have steps, by id. */
  stageById: Map<string, Stage>
  /** Whether a drawn node is hidden in a collapsed stage. */
  isHidden: (n: FlowNode) => boolean
  /** The step itself, or the card of the collapsed stage it is hidden in. */
  unitOf: (stepId: string) => string
  /** A shown jump marker that stands for a hidden step stands for its card instead. */
  pointsIn: (n: FlowNode) => boolean
}

function collapseView(model: FlowModel, closed: readonly Stage[]): CollapseView {
  const byStep = stageOfStep(model)
  const closedIds = new Set(closed.map((s) => s.id))
  const isHidden = (n: FlowNode) => {
    const s = stageOfNode({ node: n, model, byStep })

    return s !== null && closedIds.has(s)
  }
  const unitOf = (stepId: string) => {
    const s = byStep.get(stepId)

    return s !== undefined && closedIds.has(s) ? stageCardId(s) : stepId
  }
  const pointsIn = (n: FlowNode) => n.kind === "jump" && unitOf(n.stepId) !== n.stepId
  const stageById = new Map(closed.map((s) => [s.id, s]))

  return { byStep, stageById, isHidden, unitOf, pointsIn }
}

/** The drawn nodes of a collapsed model, and the card of each collapsed stage by stage id. */
interface CollapsedNodes {
  nodes: FlowNode[]
  cards: Map<string, FlowNode>
}

/** Nodes: the shown ones, and each card where its stage's first node was (keeps flow order). */
function collapseNodes(model: FlowModel, view: CollapseView): CollapsedNodes {
  const graphNode = new Map(model.stageGraph.nodes.map((n) => [n.id, n]))
  const nodes: FlowNode[] = []
  const cards = new Map<string, FlowNode>()

  for (const n of model.nodes) {
    if (view.pointsIn(n) && !view.isHidden(n)) continue

    if (!view.isHidden(n)) {
      nodes.push(n)
      continue
    }

    const s = defined(
      stageOfNode({ node: n, model, byStep: view.byStep }),
      "stageOfNode(n, model, view.byStep)",
    )

    if (cards.has(s)) continue

    const stage = defined(view.stageById.get(s), "view.stageById.get(s)")
    const card: FlowNode = {
      id: stageCardId(s),
      stepId: stageCardId(s),
      kind: "stage",
      type: "STAGE",
      group: "reuse",
      name: stage.title,
      spine: stage.nodes.some((id) => model.spine.includes(id)),
      failBadge: null,
      loopBadges: [],
      stage: n.stage,
      card: {
        stageId: s,
        steps: [...stage.nodes],
        summary: stageSummary(
          stage.nodes.flatMap((id) => {
            const node = graphNode.get(id)

            return node === undefined ? [] : [node]
          }),
        ),
        exits: [],
      },
    }

    cards.set(s, card)
    nodes.push(card)
  }

  return { nodes, cards }
}

/** The lines of a collapsed model, and the markers they added next to cards and shown steps. */
interface CollapsedLines {
  extra: Map<string, FlowNode>
  edges: Map<string, FlowEdge>
}

interface CollapseLinesInput {
  model: FlowModel
  view: CollapseView
  cards: ReadonlyMap<string, FlowNode>
}

/** Lines: kept between shown nodes; to and from a card otherwise; one per pair of ends. */
function collapseLines({ model, view, cards }: CollapseLinesInput): CollapsedLines {
  const { byStep, isHidden, unitOf, pointsIn } = view
  const nodeById = new Map(model.nodes.map((n) => [n.id, n]))
  const nameOfUnit = (unit: string) =>
    isStageCard(unit)
      ? (cards.get(unit.slice("stage:".length))?.name ?? "a stage")
      : (model.names.get(unit) ?? unit)
  const extra = new Map<string, FlowNode>()
  const edges = new Map<string, FlowEdge>()
  const add = (e: FlowEdge) => {
    const known = edges.get(e.id)

    if (!known) {
      edges.set(e.id, e)

      return
    }

    edges.set(e.id, {
      ...known,
      label: known.label ?? e.label,
      failure: known.failure && e.failure,
      loop: known.loop && e.loop,
      spine: known.spine || e.spine,
      stepEdges: [...known.stepEdges, ...e.stepEdges],
    })
  }

  for (const e of model.edges) {
    const source = nodeById.get(e.source)
    const target = nodeById.get(e.target)

    if (!source || !target) continue

    const sourceHidden = isHidden(source)
    const targetHidden = isHidden(target)

    if (!sourceHidden && !targetHidden && !pointsIn(target)) {
      add(e)
      continue
    }

    const from = sourceHidden ? unitOf(source.stepId) : source.id
    const row =
      (sourceHidden
        ? cards.get(defined(byStep.get(source.stepId), "byStep.get(source.stepId)"))
        : source
      )?.stage ?? source.stage
    let to: string

    if (target.kind === "end" || target.kind === "marker") {
      if (!targetHidden) to = target.id
      else {
        to = `${target.stepId}~${from}`

        if (!extra.has(to))
          extra.set(to, { ...target, id: to, kind: "marker", stage: row, loopBadges: [] })
      }
    } else {
      const unit = unitOf(target.stepId)

      if (unit === from) continue

      if (target.kind === "jump") {
        to = `jump:${unit}~${from}`

        if (!extra.has(to))
          extra.set(to, {
            ...target,
            id: to,
            stepId: unit,
            name: nameOfUnit(unit),
            stage: row,
            loopBadges: [],
          })
      } else to = unit
    }

    add({
      ...e,
      id: `${from}->${to}`,
      source: from,
      target: to,
      label: isStageCard(from) ? null : e.label,
    })
  }

  return { extra, edges }
}

interface NameCardExitsInput {
  all: readonly FlowNode[]
  edges: ReadonlyMap<string, FlowEdge>
  cards: ReadonlyMap<string, FlowNode>
}

/** Names on each card the ways out of its stage. */
function nameCardExits({ all, edges, cards }: NameCardExitsInput): void {
  const drawn = new Map(all.map((n) => [n.id, n]))

  for (const e of edges.values()) {
    const card = isStageCard(e.source) ? cards.get(e.source.slice("stage:".length)) : undefined

    if (!card?.card) continue

    const name = drawn.get(e.target)?.name ?? "another step"

    card.card.exits.push(e.loop ? `↺ back to ${name}` : `→ ${name}`)
  }
}

/**
 * The model with the stages in `collapsed` drawn as one card each (see the module note). With
 * none collapsed, or fewer than two stages, the model as it is.
 */
export function collapseModel(model: FlowModel, collapsed: ReadonlySet<string>): FlowModel {
  if (!showsStages(model.flowStages)) return model

  const closed = model.flowStages.filter((s) => collapsed.has(s.id) && s.nodes.length > 0)

  if (closed.length === 0) return model

  const view = collapseView(model, closed)
  const { nodes, cards } = collapseNodes(model, view)
  const { extra, edges } = collapseLines({ model, view, cards })
  const all = [...nodes, ...extra.values()]

  nameCardExits({ all, edges, cards })

  return { ...model, nodes: all, edges: [...edges.values()] }
}

/** A tile of the zoomed-out stage view: a stage, or the flow's endings. */
export interface StageTile extends Rect {
  /** A stage's id, or null for the endings. */
  stageId: string | null
  title: string
  /** "12 steps · 2 problems inside", "9 endings". */
  count: string
}

interface PluralInput {
  n: number
  one: string
  many: string
}

const plural = ({ n, one, many }: PluralInput) => `${n} ${n === 1 ? one : many}`

/** A stage's count line: its steps and the problems on them. */
export function stageCount(stage: Stage, problems: ReadonlyMap<string, number>): string {
  const n = problemsIn(stage, problems)

  return `${plural({ n: stage.nodes.length, one: "step", many: "steps" })}${n > 0 ? ` · ${plural({ n, one: "problem", many: "problems" })} inside` : ""}`
}

export function problemsIn(stage: Stage, problems: ReadonlyMap<string, number>): number {
  return stage.nodes.reduce((sum, id) => sum + (problems.get(id) ?? 0), 0)
}

interface StageTilesInput {
  laid: Laid
  model: FlowModel
  frames: readonly FlowFrame[]
  problems: ReadonlyMap<string, number>
}

/**
 * The stage view (zoomed out below STAGE_VIEW_ZOOM): a tile over each expanded stage's frame and
 * each stage card, and one "Endings" tile right of the drawing naming how the flow ends.
 */
export function stageTiles({ laid, model, frames, problems }: StageTilesInput): StageTile[] {
  if (!showsStages(model.flowStages)) return []

  const byId = new Map(model.flowStages.map((s) => [s.id, s]))
  const tiles: StageTile[] = frames.map((f) => ({
    stageId: f.stageId,
    x: f.x,
    y: f.y,
    width: f.width,
    height: f.height,
    title: `${byId.get(f.stageId)?.title ?? "Stage"}${f.parts > 1 ? ` (${f.part + 1} of ${f.parts})` : ""}`,
    count: byId.has(f.stageId)
      ? stageCount(defined(byId.get(f.stageId), "byId.get(f.stageId)"), problems)
      : "",
  }))

  for (const p of laid.nodes.values()) {
    const stage = p.node.card ? byId.get(p.node.card.stageId) : undefined

    if (!stage) continue

    tiles.push({
      stageId: stage.id,
      x: p.x,
      y: p.y,
      width: p.w,
      height: p.h,
      title: stage.title,
      count: stageCount(stage, problems),
    })
  }

  const endings = [...model.endings]

  if (endings.length > 0) {
    const all = boundsWith(laid, frames)

    tiles.push({
      stageId: null,
      x: all.x + all.width + 60,
      y: all.y,
      width: 360,
      height: Math.min(Math.max(200, all.height / 2), 600),
      title: "Endings",
      count: plural({ n: endings.length, one: "ending", many: "endings" }),
    })
  }

  return tiles
}
