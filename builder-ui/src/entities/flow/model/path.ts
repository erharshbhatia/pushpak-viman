import type { CoveragePath, EdgeRef } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
/**
 * The path view: one scenario's way through a workflow, so a
 * reviewer reads a 68-step canvas one route at a time. A path is the steps in order and, for
 * each, the edges taken into it; the canvas lights those and fades the rest.
 *
 * Three sources:
 * - a test (scenario): the steps it expects the conversation at (`expect.cursor`, a step inside
 *   a reused flow counts as that flow's step) and the steps it checks were visited
 *   (`assert.visited`), joined by the shortest way through the graph that stays on the visited
 *   steps where it can, ending at the finish with the outcome it checks (`assert.outcome`);
 * - the last test-chat run: its visits of this workflow, in order;
 * - a route the reviewer picks, one way out at a time (`exitsOf`).
 *
 * Pure; engine-generic.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { entryOf } from "./entry"
import { rootCanvasNode } from "./frame-focus"
import { specHeader } from "./spec"
import { nodesOf, stepExits, storyOfNode, type StepExit } from "./step-exits"
import { NO_VOCABULARY, storyDoc, type StoryVocabulary } from "./story"

/** One step of a path on the canvas and the lines taken into it. */
export interface PathStep {
  nodeId: string
  /** Canvas edge ids taken from the step before into this one (empty for the first, or a jump). */
  via: string[]
  /** A run's path: the visits made there. */
  seqs?: number[]
}

/** Each step's ways out, with the document they came from when known. */
export type EdgeLookup = ReadonlyMap<string, readonly StepExit[]> & { readonly spec?: JsonObject }

/** Frame paths stay exact when supplied; a root canvas can only show their outer reused flow. */
export function visiblePathNode(path: string, exits: EdgeLookup): string {
  const known = new Set([
    ...exits.keys(),
    ...[...exits.values()].flatMap((list) => list.map((e) => e.target)),
  ])

  return known.has(path) ? path : rootCanvasNode(path, exits.spec ?? {})
}

/** The API has no guarded-list index: ambiguous parallel exits are deliberately left unmarked. */
export function canvasEdgeIds(edge: EdgeRef, exits: EdgeLookup): string[] {
  const matches = canvasEdgeCandidates(edge, exits)

  return matches.length === 1 ? matches : []
}

/** The canvas edge ids an engine edge can be (one per label it may have). */
export function canvasEdgeCandidates(edge: EdgeRef, exits: EdgeLookup): string[] {
  const from = visiblePathNode(edge.source, exits)
  const to = visiblePathNode(edge.target, exits)
  const labels = new Set([
    edge.label,
    `choice.${edge.label}`,
    `option.${edge.label}`,
    edge.label.startsWith("error:") ? `business_error.${edge.label.slice(6)}` : edge.label,
  ])
  const matches = (exits.get(from) ?? []).filter(
    (exit) => exit.target === to && (!edge.label || labels.has(exit.label)),
  )

  return matches.map((exit) => exit.edgeId)
}

/** The path a coverage report walked, as canvas steps. */
export function pathFromCoverage(path: CoveragePath, exits: EdgeLookup): PathStep[] {
  const first = path.steps[0]

  if (!first) return path.nodes.map((node) => ({ nodeId: visiblePathNode(node, exits), via: [] }))

  const steps: PathStep[] = [{ nodeId: visiblePathNode(first.edge.source, exits), via: [] }]

  for (const step of path.steps) {
    const from = visiblePathNode(step.edge.source, exits)

    if (steps.at(-1)?.nodeId !== from) steps.push({ nodeId: from, via: [] })

    const nodeId = visiblePathNode(step.edge.target, exits)
    const via = canvasEdgeIds(step.edge, exits)

    if (nodeId !== from || via.length) steps.push({ nodeId, via })
  }

  return steps
}

/** A visit as the traversal report has it (only what a path needs). */
export interface PathVisit {
  seq: number
  node_id: string
  edge_label: string | null
  to_node_id: string | null
}

/** The nodes and edges a path lights. */
interface PathMarks {
  nodes: ReadonlySet<string>
  edges: ReadonlySet<string>
}

/** The nodes and edges a path lights. */
export function pathMarks(steps: readonly PathStep[]): PathMarks {
  return { nodes: new Set(steps.map((s) => s.nodeId)), edges: new Set(steps.flatMap((s) => s.via)) }
}

/** The ways out of every step, worded (for picking a route and for joining waypoints). */
export function exitsOf(
  spec: JsonObject,
  vocabulary: StoryVocabulary = NO_VOCABULARY,
): Map<string, StepExit[]> & { spec: JsonObject } {
  const nodes = nodesOf(spec)
  const known = new Set(nodes.keys())
  const doc = storyDoc(spec, vocabulary)

  return Object.assign(
    new Map(
      [...nodes].map(([id, node]) => [
        id,
        stepExits({ node, story: storyOfNode({ node, doc, vocabulary }), doc, known }),
      ]),
    ),
    { spec },
  )
}

interface ViaEdgesInput {
  exits: ReadonlyMap<string, StepExit[]>
  from: string | undefined
  to: string
}

/** The edges from `from` into `to` (the first one, or none). */
function viaEdges({ exits, from, to }: ViaEdgesInput): string[] {
  if (from === undefined) return []

  const edge = (exits.get(from) ?? []).find((e) => e.target === to)

  return edge ? [edge.edgeId] : []
}

interface CheapestWayInput {
  exits: ReadonlyMap<string, StepExit[]>
  from: string
  goals: ReadonlySet<string>
  preferred: ReadonlySet<string>
}

/**
 * The cheapest way from `from` to any of `goals`: steps off `preferred` cost much more than
 * steps on it, then fewer steps win. The steps after `from`, or null when no goal is reachable.
 */
function cheapestWay({ exits, from, goals, preferred }: CheapestWayInput): string[] | null {
  if (goals.has(from)) return []

  const cost = new Map<string, number>([[from, 0]])
  const before = new Map<string, string>()
  const open = new Set<string>([from])

  while (open.size) {
    let best: string | null = null

    for (const id of open)
      if (
        best === null ||
        defined(cost.get(id), "cost.get(id)") < defined(cost.get(best), "cost.get(best)")
      )
        best = id

    open.delete(defined(best, "best"))

    if (goals.has(defined(best, "best"))) {
      const way: string[] = []

      for (
        let at: string | undefined = defined(best, "best");
        at !== undefined && at !== from;
        at = before.get(at)
      )
        way.unshift(at)

      return way
    }

    for (const e of exits.get(defined(best, "best")) ?? []) {
      const next =
        defined(cost.get(defined(best, "best")), "cost.get(best)") +
        (preferred.has(e.target) ? 1 : 1000)

      if (next < (cost.get(e.target) ?? Infinity)) {
        cost.set(e.target, next)
        before.set(e.target, defined(best, "best"))
        open.add(e.target)
      }
    }
  }

  return null
}

/**
 * A step as a test names it: `ask_comment`, or by its frame path. A reusable part's own tests
 * run it inside a harness, so its steps read `<this workflow>/ask_comment`.
 */
function ownStep(spec: JsonObject, ref: string): string {
  const own = specHeader(spec).id

  return own !== null && ref.startsWith(`${own}/`) ? ref.slice(own.length + 1) : ref
}

/** The steps a cursor names: the step itself, or the reused-flow steps that run `<flow>/…`. */
function cursorSteps(spec: JsonObject, raw: string): Set<string> {
  const nodes = nodesOf(spec)
  const cursor = ownStep(spec, raw)

  if (!cursor.includes("/")) return nodes.has(cursor) ? new Set([cursor]) : new Set()

  const flow = cursor.slice(0, cursor.indexOf("/"))
  const out = new Set<string>()

  for (const [id, node] of nodes) {
    if (node.type !== "SUBGRAPH" || node.graph === null) continue

    if (node.graph.split("@")[0] === flow) out.add(id)
  }

  return out
}

const text = (v: JsonValue | undefined): string => (typeof v === "string" ? v : "")

interface MissedInput {
  goals: ReadonlySet<string>
  passed: ReadonlySet<string>
}

/** None of `goals` is among the steps `passed`. */
function missed({ goals, passed }: MissedInput): boolean {
  return ![...goals].some((g) => passed.has(g))
}

interface PathFromScenarioInput {
  spec: JsonObject
  scenario: JsonValue
  exits?: ReadonlyMap<string, StepExit[]>
}

/** The path a test describes (see the module note); empty when it names no step it can find. */
export function pathFromScenario({
  spec,
  scenario,
  exits = exitsOf(spec),
}: PathFromScenarioInput): PathStep[] {
  const nodes = nodesOf(spec)
  const entry = entryOf(spec) ?? ""

  if (!nodes.has(entry)) return []

  const test = asObject(scenario)
  const assert = asObject(test.assert)
  // Each visited step as the steps of this workflow it can be (a reused flow's step: its flow).
  const visitedGoals = (Array.isArray(assert.visited) ? assert.visited : []).flatMap((v) => {
    const goals = cursorSteps(spec, text(v))

    return goals.size > 0 ? [goals] : []
  })
  const visited = new Set(visitedGoals.flatMap((goals) => [...goals]))

  // Waypoints in script order: each expected cursor, and a fresh start after a new conversation.
  type Waypoint = { goals: Set<string>; restart: boolean }
  const waypoints: Waypoint[] = []

  for (const raw of Array.isArray(test.script) ? test.script : []) {
    const item = asObject(raw)

    if (item.contact !== undefined && asObject(item.contact).new === true) {
      waypoints.push({ goals: new Set([entry]), restart: true })
      continue
    }

    const cursor = text(asObject(item.expect).cursor)

    if (!cursor) continue

    const goals = cursorSteps(spec, cursor)

    if (goals.size) waypoints.push({ goals, restart: false })
  }

  // Then the visited steps the waypoints did not pass, in the order the test lists them.
  const outcome = text(assert.outcome)
  const finishes = new Set(
    [...nodes].flatMap(([id, node]) =>
      node.type === "COMPLETE" && outcome !== "" && (node.outcome ?? "") === outcome ? [id] : [],
    ),
  )

  const steps: PathStep[] = [{ nodeId: entry, via: [] }]
  const passed = new Set<string>([entry])
  const go = (point: Waypoint) => {
    const last = defined(steps[steps.length - 1], "steps[steps.length - 1]").nodeId

    if (point.restart) {
      steps.push({ nodeId: entry, via: [] })
      passed.add(entry)

      return
    }

    const way = cheapestWay({ exits, from: last, goals: point.goals, preferred: visited })

    if (way === null) {
      // Not reachable from here (another conversation, a step reached by expiry): jump to it.
      const goal = defined([...point.goals][0], "[...point.goals][0]")

      steps.push({ nodeId: goal, via: [] })
      passed.add(goal)

      return
    }

    let from = last

    for (const id of way) {
      steps.push({ nodeId: id, via: viaEdges({ exits, from, to: id }) })
      passed.add(id)
      from = id
    }
  }

  for (const point of waypoints) go(point)

  for (const goals of visitedGoals) if (missed({ goals, passed })) go({ goals, restart: false })

  if (finishes.size) {
    const last = defined(steps[steps.length - 1], "steps[steps.length - 1]").nodeId
    const way = cheapestWay({ exits, from: last, goals: finishes, preferred: visited })

    if (way) go({ goals: finishes, restart: false })
  }

  return steps
}

interface PathFromVisitsInput {
  spec: JsonObject
  visits: readonly PathVisit[]
  exits?: ReadonlyMap<string, StepExit[]>
}

/** The path a run took: its visits of this workflow in order, each joined by the edge it left by. */
export function pathFromVisits({
  spec,
  visits,
  exits = exitsOf(spec),
}: PathFromVisitsInput): PathStep[] {
  const nodes = nodesOf(spec)
  const ordered = visits.filter((v) => nodes.has(v.node_id)).toSorted((a, b) => a.seq - b.seq)
  const steps: PathStep[] = []
  let left: PathVisit | null = null

  for (const visit of ordered) {
    const out = left ? (exits.get(left.node_id) ?? []) : []
    // Still there (a question answered, a wait woken): no line was taken, not even one to itself.
    const stayed = left !== null && left.edge_label === null && left.node_id === visit.node_id
    const edge =
      left && !stayed
        ? (out.find(
            (e) => e.label === defined(left, "left").edge_label && e.target === visit.node_id,
          ) ?? out.find((e) => e.target === visit.node_id))
        : undefined
    const same =
      steps.length > 0 &&
      defined(steps[steps.length - 1], "steps[steps.length - 1]").nodeId === visit.node_id &&
      !edge

    // A step visited again without leaving (a question asked again, a wait woken) is one step.
    if (!same)
      steps.push({ nodeId: visit.node_id, via: edge ? [edge.edgeId] : [], seqs: [visit.seq] })
    else
      defined(
        defined(steps[steps.length - 1], "steps[steps.length - 1]").seqs,
        "steps[steps.length - 1].seqs",
      ).push(visit.seq)

    left = visit
  }

  return steps
}

/** A picked route one step longer: `exit` taken from the last step. */
export function extendRoute(steps: readonly PathStep[], exit: StepExit): PathStep[] {
  return [...steps, { nodeId: exit.target, via: [exit.edgeId] }]
}

/** A picked route's start: the workflow's first step, or nothing. */
export function routeStart(spec: JsonObject): PathStep[] {
  const entry = entryOf(spec) ?? ""

  return nodesOf(spec).has(entry) ? [{ nodeId: entry, via: [] }] : []
}
