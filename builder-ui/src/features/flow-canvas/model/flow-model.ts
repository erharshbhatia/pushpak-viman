/**
 * The n8n-style reading of a workflow: what is drawn, and what is folded into a badge or the
 * node details drawer. Pure; no layout here (see layout.ts).
 *
 * - Every exit of every step is kept in `exits` (the drawer lists them all).
 * - Real branches (answers, yes/no, cases, outcomes, update vs timeout, refusals) are drawn with
 *   a small label; a step whose ordinary exits all lead to one place draws one unlabelled line.
 * - Failure exits (error, unknown, failed, exhausted, sla_breach, skip, timeout on non-waits)
 *   are not drawn: they become a red badge. Only an unusual failure target (not an ending and
 *   not the workflow's usual failure target) is drawn, thin and red.
 * - Endings (finish, fail, hand to a person, closing replies that only lead to a finish) are
 *   small round nodes; an ending reached from several places is repeated next to each source.
 * - A line going back to an earlier step is a loop (dashed, "↺"), left out of the layout.
 */
import {
  friendlyOf,
  specNodeNames,
  exitsOf,
  mainPath,
  type MainPath,
  type SpineEdge,
  type SpineNode,
  resolveStages,
  type Stage,
  type StageEdge,
  type StageGraph,
  isFailureExit,
  nodesOf,
  type StepExit,
  entryOf,
} from "@/entities/flow"
import type { NodeSpec, StoryVocabulary } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
import type { JsonObject } from "@/shared/lib/json"

import { balancedRows, stageRows, type RowGraph } from "./rows"

/** The family of a node type, which sets its colour and its kind line in the drawer. */
export type Group =
  | "talk"
  | "lookup"
  | "act"
  | "decide"
  | "wait"
  | "ai"
  | "reuse"
  | "finish"
  | "person"

const GROUP_OF = {
  COLLECT: "talk",
  CONFIRM: "talk",
  CHOOSE: "talk",
  INFORM: "talk",
  RESPOND: "talk",
  FETCH: "lookup",
  ACT: "act",
  SET: "act",
  BRANCH: "decide",
  DECIDE: "decide",
  WAIT_EVENT: "wait",
  WAIT_TIMER: "wait",
  EXTRACT: "ai",
  AGENT: "ai",
  SUBGRAPH: "reuse",
  COMPLETE: "finish",
  FAIL: "finish",
  HANDOFF: "person",
} satisfies Record<string, Group>

export const GROUP_LABEL = {
  talk: "Talk",
  lookup: "Look up",
  act: "Act",
  decide: "Decide",
  wait: "Wait",
  ai: "AI",
  reuse: "Reuse",
  finish: "Finish",
  person: "Hand to a person",
} satisfies Record<Group, string>

/** The group of a node type; a type the canvas does not know is an action. */
export function groupOf(type: string): Group {
  return lookup(GROUP_OF, type) ?? "act"
}

/**
 * The drawer's kind line in words: the group, then the kind's friendly title ("Talk · Ask a yes/no
 * question"). Never the type code (node ids and type codes never show),
 * so a kind the catalog words do not know shows its group alone.
 */
export function kindLabel(type: string): string {
  const group = GROUP_LABEL[groupOf(type)]
  const { title } = friendlyOf(type)

  return title === type ? group : `${group} · ${title}`
}

const TERMINALS = new Set(["COMPLETE", "FAIL", "HANDOFF"])

/** Whether an exit is a failure the canvas folds into the red badge (`step-exits.ts` in entities). */
export { isFailureExit }

/** One exit of a step as the drawer lists it, with the line that draws it (if any). */
export interface ExitInfo {
  label: string
  words: string
  target: string
  targetName: string
  failure: boolean
  /** The step edge id (`<source>--<label>--<index>`), as tests and runs name it. */
  edgeId: string
  /** The drawn line that carries it, or null when it is folded into a badge. */
  drawnAs: string | null
  loop: boolean
}

/** `stage`: a collapsed stage drawn as one card (`stage-frames.ts collapseModel`). */
export type NodeKind = "step" | "end" | "marker" | "jump" | "stage"

/** A failure exit folded into a step's badge: its words and where it goes. */
export interface FoldedExit {
  words: string
  targetName: string
}

/** A step's red badge: the main place its folded failures go, and every folded failure exit. */
export interface FoldedFailures {
  targetName: string
  items: FoldedExit[]
}

/** A drawn node: a step, an ending (or its repeat), a jump marker, or a collapsed stage. */
export interface FlowNode {
  /**
   * Canvas id: the step id, `<ending>~<source>` for a repeated ending, `jump:<step>~<source>` for a
   * jump.
   */
  id: string
  stepId: string
  kind: NodeKind
  type: string
  group: Group
  name: string
  spine: boolean
  /** Failures folded into a badge: the main target and every hidden failure exit. */
  failBadge: FoldedFailures | null
  /** Loops shown as a badge instead of a line (decided after layout). */
  loopBadges: string[]
  /** The stage (row) it sits in. */
  stage: number
  /** A collapsed stage's card (kind `stage` only). */
  card?: StageCardInfo | undefined
}

/** What a collapsed stage's card says. */
export interface StageCardInfo {
  stageId: string
  /** The steps it stands for. */
  steps: string[]
  /** "2 questions · 3 look-ups · 1 action". */
  summary: string
  /** Its ways out: "→ Get the amount", "→ Finish: paid", "↺ back to Check lock". */
  exits: string[]
}

/** A drawn line: the step exits it carries, and how it is drawn (label, failure, loop, spine). */
export interface FlowEdge {
  id: string
  source: string
  target: string
  label: string | null
  failure: boolean
  loop: boolean
  spine: boolean
  /** The step edge ids this line carries. */
  stepEdges: string[]
}

/** The workflow's usual failure target: the place most steps fall back to, and how many. */
export interface UsualFailure {
  target: string
  targetName: string
  steps: number
}

/** The canvas's reading of a workflow: what is drawn, every exit, the rows and the stages. */
export interface FlowModel {
  nodes: FlowNode[]
  edges: FlowEdge[]
  exits: Map<string, ExitInfo[]>
  names: Map<string, string>
  spine: string[]
  entry: string
  endings: Set<string>
  usualFailure: UsualFailure | null
  stepCount: number
  hiddenExits: number
  /** The rows the layout draws (the main path cut into rows, or the stages). */
  stages: Stage[]
  /** With rows by stage: the stage each row is part of (index-aligned with `stages`), else null. */
  rowStage: (string | null)[]
  /**
   * The flow's stages: the author's saved ones (`layout.stages`) kept on load,
   * else the suggestion. Steps by id; endings are in none. Layout only, never the graph.
   */
  flowStages: Stage[]
  /** What the stages were suggested from (types and names, for a stage card's summary). */
  stageGraph: StageGraph
}

/** How many ordinary lines into one step make it a busy step (repeated as jumps). */
const HUB_MIN = 3

/** A short label for a group of exits that lead to one place. */
function shortLabel(words: string[]): string {
  const clean = words.map((w) => w.replace(/^If\s+/i, "").replace(/^./, (c) => c.toUpperCase()))
  const joined = clean.join(" / ")

  if (joined.length <= 26) return joined

  const first =
    defined(clean[0], "clean[0]").length > 24
      ? `${defined(clean[0], "clean[0]").slice(0, 22)}…`
      : defined(clean[0], "clean[0]")

  return clean.length > 1 ? `${first} +${clean.length - 1}` : first
}

interface BackEdgesInput {
  entry: string
  exits: Map<string, StepExit[]>
  order: string[]
  typeById: Map<string, string>
}

/**
 * Edges that go back to a step still open in a depth-first walk from the entry (business order).
 */
function backEdges({ entry, exits, order, typeById }: BackEdgesInput): Set<string> {
  const back = new Set<string>()
  const state = new Map<string, 1 | 2>()
  const sorted = (id: string) => {
    const type = typeById.get(id) ?? ""
    const all = exits.get(id) ?? []

    return [
      ...all.filter((e) => !isFailureExit({ type, label: e.label })),
      ...all.filter((e) => isFailureExit({ type, label: e.label })),
    ]
  }
  const walk = (start: string) => {
    if (state.has(start)) return

    const stack: { id: string; out: StepExit[]; i: number }[] = [
      { id: start, out: sorted(start), i: 0 },
    ]

    state.set(start, 1)

    while (stack.length) {
      const top = defined(stack[stack.length - 1], "stack[stack.length - 1]")

      if (top.i < top.out.length) {
        const e = defined(top.out[top.i++], "top.out[top.i++]")
        const s = state.get(e.target)

        if (s === 1) back.add(e.edgeId)
        else if (s === undefined) {
          state.set(e.target, 1)
          stack.push({ id: e.target, out: sorted(e.target), i: 0 })
        }

        continue
      }

      state.set(top.id, 2)
      stack.pop()
    }
  }

  walk(entry)

  for (const id of order) walk(id)

  return back
}

/** How to read the workflow: hidden exits shown or not, the rows, and the saved stages. */
export interface ModelOptions {
  /** Draw every failure exit as a line (what the default view hides). */
  showAll: boolean
  /**
   * How many rows to cut the main path into (1: one line). A line from one row into another
   * that is not the main path becomes a small "jump" marker next to its source (like a repeated
   * ending). 'stages' uses the flow's stages (`flowStages`) as rows.
   */
  rows: number | "stages"
  /** With 'stages': a stage of more steps than this wraps over several rows (default: never). */
  rowSteps?: number | undefined
  /** The author's saved stages (`layout.stages`); absent, the stages are suggested. */
  saved?: readonly Stage[] | null | undefined
}

/** What every phase of `buildModel` reads: the stored steps, their types, names and exits. */
interface FlowFacts {
  stored: Map<string, NodeSpec>
  /** Step ids in document order. */
  order: string[]
  typeById: Map<string, string>
  nameOf: (id: string) => string
  stepExits: Map<string, StepExit[]>
  entry: string
}

/** Endings: finishes, fails, hand-offs, and a reply whose only ordinary way on is a finish. */
function findEndings(facts: FlowFacts): Set<string> {
  const { order, typeById, stepExits, entry } = facts
  const endings = new Set(
    order.filter((id) => TERMINALS.has(defined(typeById.get(id), "typeById.get(id)"))),
  )

  for (const id of order) {
    const type = defined(typeById.get(id), "typeById.get(id)")

    if (type !== "RESPOND" && type !== "INFORM") continue

    const normal = (stepExits.get(id) ?? []).filter((e) => !isFailureExit({ type, label: e.label }))
    const targets = new Set(normal.map((e) => e.target))
    const only = [...targets][0]

    if (
      targets.size === 1 &&
      only &&
      ["COMPLETE", "FAIL"].includes(defined(typeById.get(only), "typeById.get(only)")) &&
      id !== entry
    )
      endings.add(id)
  }

  return endings
}

/** The main path, as the builder finds it (loops back left out). */
function findSpine(facts: FlowFacts, back: ReadonlySet<string>): MainPath {
  const { stored, order, typeById, stepExits, entry } = facts
  const spineNodes: SpineNode[] = order.map((id) => ({
    id,
    type: defined(typeById.get(id), "typeById.get(id)"),
    outcome: stored.get(id)?.outcome || undefined,
  }))
  const spineEdges: SpineEdge[] = []
  const rank = new Map<string, number>()

  for (const [id, list] of stepExits) {
    list.forEach((e, i) => {
      if (back.has(e.edgeId)) return

      spineEdges.push({ id: e.edgeId, source: id, target: e.target, label: e.label })
      // A side option ("Main menu") is never the main path, however short it is.
      rank.set(e.edgeId, e.label.startsWith("option.") ? 30 : i)
    })
  }

  return mainPath({
    nodes: spineNodes,
    edges: spineEdges,
    entry,
    rankOf: (e) => rank.get(e.id) ?? 0,
  })
}

/** The workflow's usual failure target before it is named: where it is, and how many steps. */
interface UsualTarget {
  target: string
  steps: number
}

/** The usual failure target: the one most steps fall back to. */
function findUsualFailure(facts: FlowFacts, endings: ReadonlySet<string>): UsualTarget | null {
  const { order, typeById, stepExits } = facts
  const failCount = new Map<string, Set<string>>()

  for (const id of order) {
    if (endings.has(id)) continue

    for (const e of stepExits.get(id) ?? []) {
      if (!isFailureExit({ type: defined(typeById.get(id), "typeById.get(id)"), label: e.label }))
        continue

      failCount.set(e.target, (failCount.get(e.target) ?? new Set()).add(id))
    }
  }

  let usual: UsualTarget | null = null

  for (const [target, sources] of failCount) {
    if (!usual || sources.size > usual.steps) usual = { target, steps: sources.size }
  }

  return usual
}

/** A line to draw from one step to one place, with the exits it carries. */
interface Draft {
  source: string
  target: string
  exits: StepExit[]
  failure: boolean
}

/** The lines per source step, every exit as the drawer lists it, and the failures folded away. */
interface DraftLines {
  drafts: Draft[]
  exits: Map<string, ExitInfo[]>
  badges: Map<string, FoldedFailures | null>
  hidden: number
}

interface DraftLinesInput {
  facts: FlowFacts
  endings: ReadonlySet<string>
  back: ReadonlySet<string>
  usual: UsualTarget | null
  showAll: boolean
}

/**
 * Lines, per source step: ordinary exits to one place share a line; a failure exit rides on an
 * ordinary line to the same place, is drawn when shown or unusual, else is folded into a badge.
 */
function draftLines({ facts, endings, back, usual, showAll }: DraftLinesInput): DraftLines {
  const { order, typeById, nameOf, stepExits } = facts
  const drafts: Draft[] = []
  const exits = new Map<string, ExitInfo[]>()
  const badges = new Map<string, FoldedFailures | null>()
  let hidden = 0

  for (const id of order) {
    const type = defined(typeById.get(id), "typeById.get(id)")
    const list = stepExits.get(id) ?? []
    const infos: ExitInfo[] = list.map((e) => ({
      label: e.label,
      words: e.words,
      target: e.target,
      targetName: nameOf(e.target),
      failure: isFailureExit({ type, label: e.label }),
      edgeId: e.edgeId,
      drawnAs: null,
      loop: back.has(e.edgeId),
    }))

    exits.set(id, infos)

    if (endings.has(id)) continue // an ending's own exits live in the drawer only

    const byTarget = new Map<string, Draft>()
    const hiddenHere: ExitInfo[] = []

    list.forEach((e, i) => {
      const info = defined(infos[i], "infos[i]")

      if (!info.failure) {
        const d = byTarget.get(e.target) ?? {
          source: id,
          target: e.target,
          exits: [],
          failure: false,
        }

        d.failure = false
        d.exits.push(e)
        byTarget.set(e.target, d)
      }
    })
    list.forEach((e, i) => {
      const info = defined(infos[i], "infos[i]")

      if (!info.failure) return

      const existing = byTarget.get(e.target)
      const unusual = !endings.has(e.target) && e.target !== usual?.target

      if (existing && !existing.failure) {
        existing.exits.push(e) // same place as an ordinary exit: rides on that line
      } else if (showAll || unusual) {
        const d = existing ?? { source: id, target: e.target, exits: [], failure: true }

        d.exits.push(e)
        byTarget.set(e.target, d)
      } else {
        hiddenHere.push(info)
        hidden++
      }
    })
    drafts.push(...byTarget.values())

    if (hiddenHere.length) {
      const counts = new Map<string, number>()

      for (const h of hiddenHere) counts.set(h.target, (counts.get(h.target) ?? 0) + 1)

      const main = defined(
        [...counts].toSorted((a, b) => b[1] - a[1])[0],
        "[...counts].toSorted((a, b) => b[1] - a[1])[0]",
      )[0]

      badges.set(id, {
        targetName: nameOf(main),
        items: hiddenHere.map((h) => ({ words: h.words, targetName: h.targetName })),
      })
    }
  }

  return { drafts, exits, badges, hidden }
}

/** By source step, how many ordinary places it leads to (a label only where it really branches). */
function ordinaryTargetCounts(drafts: readonly Draft[]): Map<string, number> {
  const ordinaryTargets = new Map<string, number>()

  for (const d of drafts)
    if (!d.failure) ordinaryTargets.set(d.source, (ordinaryTargets.get(d.source) ?? 0) + 1)

  return ordinaryTargets
}

/** By ending, how many ordinary lines reach it (from 2+ places it is drawn next to each). */
function endingCounts(drafts: readonly Draft[], endings: ReadonlySet<string>): Map<string, number> {
  const endIn = new Map<string, number>()

  for (const d of drafts)
    if (!d.failure && endings.has(d.target)) endIn.set(d.target, (endIn.get(d.target) ?? 0) + 1)

  return endIn
}

interface FindHubJumpsInput {
  drafts: readonly Draft[]
  endings: ReadonlySet<string>
  back: ReadonlySet<string>
  spineEdgeSet: ReadonlySet<string>
}

/**
 * Busy steps: a step that 4+ ordinary lines lead into (like "Ask for feedback" after every reply)
 * keeps one real line in (the main path's, else the first); the others become a jump marker next
 * to their source, as repeated endings do.
 */
function findHubJumps({ drafts, endings, back, spineEdgeSet }: FindHubJumpsInput): Set<Draft> {
  const hubIn = new Map<string, Draft[]>()

  for (const d of drafts) {
    if (d.failure || endings.has(d.target) || d.exits.every((e) => back.has(e.edgeId))) continue

    const list = hubIn.get(d.target)

    if (list) list.push(d)
    else hubIn.set(d.target, [d])
  }

  const hubJumps = new Set<Draft>()

  for (const [, list] of hubIn) {
    if (list.length < HUB_MIN) continue

    const keep =
      list.find((d) => d.exits.some((e) => spineEdgeSet.has(e.edgeId))) ??
      defined(list[0], "list[0]")

    for (const d of list) if (d !== keep) hubJumps.add(d)
  }

  return hubJumps
}

interface RowGraphOfInput {
  facts: FlowFacts
  drafts: readonly Draft[]
  spine: MainPath
  endings: ReadonlySet<string>
}

/** Stages, as the builder suggests them: the rows of the "rows" layout. */
function rowGraphOf({ facts, drafts, spine, endings }: RowGraphOfInput): RowGraph {
  const { order, typeById, nameOf, entry } = facts

  return {
    nodes: order.map((id) => ({
      id,
      type: defined(typeById.get(id), "typeById.get(id)"),
      name: nameOf(id),
      business: typeById.get(id) === "ACT" || typeById.get(id) === "FETCH",
    })),
    edges: drafts.flatMap((d) =>
      d.failure ? [] : [{ id: `${d.source}->${d.target}`, source: d.source, target: d.target }],
    ),
    entry,
    spine: spine.nodes,
    endings,
  }
}

/**
 * The graph the flow's stages are cut from: over every way between
 * steps, failures included, so a step only a failure reaches still joins the stage of the
 * step it hangs off.
 */
function stageGraphOf(facts: FlowFacts, rowGraph: RowGraph): StageGraph {
  const { stored, stepExits } = facts
  const stageEdges = new Map<string, StageEdge>()

  for (const [id, list] of stepExits)
    for (const e of list) {
      const key = `${id}->${e.target}`

      if (e.target !== id && stored.has(e.target) && !stageEdges.has(key))
        stageEdges.set(key, { id: key, source: id, target: e.target })
    }

  return { ...rowGraph, edges: [...stageEdges.values()] }
}

/** The rows the layout draws, and for rows by stage the stage each row is part of. */
interface ModelRows {
  stages: Stage[]
  rowStage: (string | null)[]
}

interface ModelRowsInput {
  options: ModelOptions
  rowGraph: RowGraph
  flowStages: readonly Stage[]
  order: string[]
}

/** The rows: the stages (wrapped at `rowSteps`), the main path cut into rows, or one row. */
function modelRows({ options, rowGraph, flowStages, order }: ModelRowsInput): ModelRows {
  if (options.rows === "stages") {
    const byStage = stageRows({
      graph: rowGraph,
      stages: flowStages,
      maxSteps: options.rowSteps ?? Infinity,
    })

    return { stages: byStage.map((r) => r.row), rowStage: byStage.map((r) => r.stageId) }
  }

  const stages: Stage[] =
    options.rows > 1
      ? balancedRows(rowGraph, options.rows)
      : [{ id: "all", title: "", nodes: order }]

  return { stages, rowStage: stages.map(() => null) }
}

/** What the drawing needs besides the facts: the main path, the lines, the hubs and the rows. */
interface DrawInputs {
  endings: ReadonlySet<string>
  back: ReadonlySet<string>
  spine: MainPath
  lines: DraftLines
  hubJumps: ReadonlySet<Draft>
  stages: readonly Stage[]
}

interface StepNodeInput {
  id: string
  kind: NodeKind
  canvasId?: string
  stage?: number
}

/**
 * The drawn nodes and lines: every step that is not an ending, an ending at each line into it
 * (repeated when 2+ places reach it), a jump marker for a hub's extra lines and lines between rows
 * off the main path, then every ending no line reaches. Marks each drawn exit's `drawnAs`.
 */
function drawModel(facts: FlowFacts, input: DrawInputs): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const { order, typeById, nameOf } = facts
  const { endings, back, spine, lines, hubJumps, stages } = input
  const { drafts, exits, badges } = lines
  const spineNodeSet = new Set(spine.nodes)
  const spineEdgeSet = new Set(spine.edges)
  const ordinaryTargets = ordinaryTargetCounts(drafts)
  const endIn = endingCounts(drafts, endings)
  const rowsOn = stages.length > 1
  const stageOfStep = new Map<string, number>()

  stages.forEach((st, i) => st.nodes.forEach((id) => stageOfStep.set(id, i)))
  const stageOf = (id: string) => stageOfStep.get(id) ?? 0

  const nodes: FlowNode[] = []
  const nodeIds = new Set<string>()
  const addNode = (n: FlowNode) => {
    if (nodeIds.has(n.id)) return

    nodeIds.add(n.id)
    nodes.push(n)
  }
  const stepNode = ({ id, kind, canvasId = id, stage = stageOf(id) }: StepNodeInput): FlowNode => ({
    id: canvasId,
    stepId: id,
    kind,
    type: defined(typeById.get(id), "typeById.get(id)"),
    group: groupOf(defined(typeById.get(id), "typeById.get(id)")),
    name: nameOf(id),
    spine: spineNodeSet.has(id),
    failBadge: kind === "step" ? (badges.get(id) ?? null) : null,
    loopBadges: [],
    stage,
  })

  for (const id of order) if (!endings.has(id)) addNode(stepNode({ id, kind: "step" }))

  const edges: FlowEdge[] = []

  for (const d of drafts) {
    let target = d.target
    const onSpine = d.exits.some((e) => spineEdgeSet.has(e.edgeId))
    const loop = d.exits.every((e) => back.has(e.edgeId))

    if (endings.has(d.target)) {
      const repeated = !d.failure && (endIn.get(d.target) ?? 0) >= 2

      target = repeated ? `${d.target}~${d.source}` : d.target
      // An ending sits in the row of (one of) the steps that lead to it.
      addNode(
        stepNode({
          id: d.target,
          kind: repeated ? "marker" : "end",
          canvasId: target,
          stage: stageOf(d.source),
        }),
      )
    } else if (
      hubJumps.has(d) ||
      (rowsOn && !onSpine && !loop && stageOf(d.source) !== stageOf(d.target))
    ) {
      target = `jump:${d.target}~${d.source}`
      addNode(stepNode({ id: d.target, kind: "jump", canvasId: target, stage: stageOf(d.source) }))
    }

    const id = `${d.source}->${target}`
    const branching = (ordinaryTargets.get(d.source) ?? 0) > 1
    const label = d.failure || branching ? shortLabel(d.exits.map((e) => e.words)) : null

    edges.push({
      id,
      source: d.source,
      target,
      label,
      failure: d.failure,
      loop,
      spine: onSpine,
      stepEdges: d.exits.map((e) => e.edgeId),
    })

    for (const e of d.exits) {
      const info = defined(exits.get(d.source), "exits.get(d.source)").find(
        (x) => x.edgeId === e.edgeId,
      )

      if (info) info.drawnAs = id
    }
  }

  // An ending nothing draws a line to is still a card (the workflow's start, a step on no way,
  // one only a folded failure reaches): the author must see, select and connect every Finish
  // step.
  const drawnSteps = new Set(nodes.map((n) => n.stepId))

  for (const id of order)
    if (endings.has(id) && !drawnSteps.has(id)) addNode(stepNode({ id, kind: "end" }))

  return { nodes, edges }
}

interface BuildModelInput {
  spec: JsonObject
  vocabulary: StoryVocabulary
  options: ModelOptions
}

/** The canvas's reading of `spec`: drawn nodes and lines, every exit, the rows and the stages. */
export function buildModel({ spec, vocabulary, options }: BuildModelInput): FlowModel {
  const stored = nodesOf(spec)
  const order = [...stored.keys()]
  const typeById = new Map(order.map((id) => [id, stored.get(id)?.type ?? "UNKNOWN"]))
  const names = specNodeNames(spec, vocabulary)
  const nameOf = (id: string) => names.get(id) ?? id
  const stepExits = exitsOf(spec, vocabulary)
  const entry = entryOf(spec) ?? ""
  const facts: FlowFacts = { stored, order, typeById, nameOf, stepExits, entry }
  const endings = findEndings(facts)
  const back = backEdges({ entry, exits: stepExits, order, typeById })
  const spine = findSpine(facts, back)
  const usual = findUsualFailure(facts, endings)
  const lines = draftLines({ facts, endings, back, usual, showAll: options.showAll })
  const hubJumps = findHubJumps({
    drafts: lines.drafts,
    endings,
    back,
    spineEdgeSet: new Set(spine.edges),
  })
  const rowGraph = rowGraphOf({ facts, drafts: lines.drafts, spine, endings })
  const stageGraph = stageGraphOf(facts, rowGraph)
  const flowStages = resolveStages(options.saved ?? null, stageGraph)
  const { stages, rowStage } = modelRows({ options, rowGraph, flowStages, order })
  const { nodes, edges } = drawModel(facts, { endings, back, spine, lines, hubJumps, stages })
  let usualFailure: UsualFailure | null = null

  if (usual) usualFailure = { ...usual, targetName: nameOf(usual.target) }

  return {
    nodes,
    edges,
    exits: lines.exits,
    names,
    spine: spine.nodes,
    entry,
    endings,
    usualFailure,
    stepCount: order.length,
    hiddenExits: lines.hidden,
    stages,
    rowStage,
    flowStages,
    stageGraph,
  }
}
