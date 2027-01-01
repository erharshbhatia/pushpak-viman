import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
/**
 * Stages: a big flow read as a handful of named parts along its
 * main path ("Identify the customer's account", "Check lock and get outstanding", …). Stages
 * live in the draft's `layout` only (`layout.stages`), never in the graph, so they never change
 * what runs or the graph's checksum.
 *
 * - **Suggested** from structure when the author has saved none: the main path (`spine.ts`) is
 *   cut where the flow changes purpose. A cut is cheap where branches have rejoined (few lines
 *   cross it) and is favoured right after a reused flow that starts the conversation (an
 *   identify flow), after a yes/no go-ahead question, and before the first step that follows the
 *   last action or wait (closing and feedback). Stage sizes are kept near even.
 * - Every step of the flow belongs to exactly one stage: a main-path step to the stage it was
 *   cut into, any other step to the stage of the main-path step that dominates it from the
 *   start, a step the start never reaches to "Not reached from the start". Endings (the lane on
 *   the right, `declutter.ts hubs`) belong to no stage: they stay shared.
 * - Named in plain words from the steps' own names (the catalog titles via `node-names.ts`).
 * - Deterministic: the same graph gives the same stages.
 *
 * Pure and engine-generic: it reads node types, groups, names and edges.
 */

/** One named part of a flow: its id, its name and the steps it holds. */
export interface Stage {
  id: string
  title: string
  /** Canvas node ids, in flow order. */
  nodes: string[]
}

/** A step as stages read it: its type, its name and what kind of work it does. */
export interface StageNode {
  id: string
  type: string
  /** The step's one name (its card title). */
  name: string
  /** The node type's catalog group (`dialogue`, `data`, `effect`, `async`, `hierarchy`, …). */
  group?: string | undefined
  /** An action or look-up on a business system (not the engine's own bookkeeping). */
  business?: boolean | undefined
}

/** A line between two steps, as stages read it. */
export interface StageEdge {
  id: string
  source: string
  target: string
}

/** The flow as stages read it: steps, lines, the start, the main path and the endings. */
export interface StageGraph {
  nodes: readonly StageNode[]
  edges: readonly StageEdge[]
  entry: string | null
  /** The main path's node ids from the entry. */
  spine: readonly string[]
  /** Endings (the lane): in no stage. */
  endings: ReadonlySet<string>
}

/** The name of the stage that holds the steps the start never reaches. */
export const UNREACHED_TITLE = "Not reached from the start"
/** A flow too small to cut is one stage. */
export const ONE_STAGE_TITLE = "All steps"
/** The most stages a flow is cut into. */
export const MAX_STAGES = 8
const REJOIN_BONUS = 1.5
const SIZE_COST = 1.5
const MIN_STAGE = 3
const K_COST = 1
/** A stage name is kept to this many characters. */
const TITLE_MAX = 48

const QUESTIONS = new Set(["CHOOSE", "CONFIRM", "COLLECT"])
const REPLIES = new Set(["RESPOND", "INFORM"])
const WAITS = new Set(["WAIT_EVENT", "WAIT_TIMER"])
const DATA = new Set(["SET", "BRANCH", "DECIDE"])

interface PushToInput {
  lists: Map<string, string[]>
  key: string
  value: string
}

/** Adds `value` to the list under `key`, starting the list when it is the first. */
function pushTo({ lists, key, value }: PushToInput): void {
  const list = lists.get(key)

  if (list) list.push(value)
  else lists.set(key, [value])
}

interface DominatorsInput {
  nodeIds: readonly string[]
  edges: readonly StageEdge[]
  entry: string | null
}

/** Immediate dominators from `entry` (Cooper, Harvey and Kennedy), for the nodes it reaches. */
export function dominators({ nodeIds, edges, entry }: DominatorsInput): Map<string, string> {
  const idom = new Map<string, string>()

  if (entry === null || !nodeIds.includes(entry)) return idom

  const known = new Set(nodeIds)
  const out = new Map<string, string[]>()
  const into = new Map<string, string[]>()

  for (const e of edges) {
    if (!known.has(e.source) || !known.has(e.target)) continue

    pushTo({ lists: out, key: e.source, value: e.target })
    pushTo({ lists: into, key: e.target, value: e.source })
  }

  // Reverse postorder of an iterative depth-first walk.
  const post: string[] = []
  const seen = new Set([entry])
  const stack: { id: string; next: number }[] = [{ id: entry, next: 0 }]

  while (stack.length) {
    const top = defined(stack[stack.length - 1], "stack[stack.length - 1]")
    const exits = out.get(top.id) ?? []

    if (top.next < exits.length) {
      const t = defined(exits[top.next++], "exits[top.next++]")

      if (!seen.has(t)) {
        seen.add(t)
        stack.push({ id: t, next: 0 })
      }

      continue
    }

    post.push(top.id)
    stack.pop()
  }

  const order = new Map(post.map((id, i) => [id, i]))
  const rpo = post.toReversed()

  idom.set(entry, entry)
  const intersect = (a: string, b: string) => {
    let x = a
    let y = b

    while (x !== y) {
      while (defined(order.get(x), "order.get(x)") < defined(order.get(y), "order.get(y)"))
        x = defined(idom.get(x), "idom.get(x)")

      while (defined(order.get(y), "order.get(y)") < defined(order.get(x), "order.get(x)"))
        y = defined(idom.get(y), "idom.get(y)")
    }

    return x
  }

  for (let changed = true; changed;) {
    changed = false

    for (const id of rpo) {
      if (id === entry) continue

      let pick: string | null = null

      for (const p of into.get(id) ?? []) {
        if (!idom.has(p)) continue

        pick = pick === null ? p : intersect(p, pick)
      }

      if (pick !== null && idom.get(id) !== pick) {
        idom.set(id, pick)
        changed = true
      }
    }
  }

  return idom
}

interface Owned {
  /** The main path's steps (endings left out). */
  spine: string[]
  /** Node → index of the main-path step that owns it; -1 when the start never reaches it. */
  owner: Map<string, number>
}

/** Which main-path step owns each step: the nearest one that dominates it. */
function owners(graph: StageGraph): Owned {
  const ids = graph.nodes.map((n) => n.id)
  const spine = graph.spine.filter((id) => !graph.endings.has(id) && ids.includes(id))
  const at = new Map(spine.map((id, i) => [id, i]))
  const idom = dominators({ nodeIds: ids, edges: graph.edges, entry: graph.entry })
  const owner = new Map<string, number>()

  for (const id of ids) {
    if (graph.endings.has(id)) continue

    let cur: string | undefined = id
    let pos = -1

    for (let guard = 0; cur !== undefined && guard <= ids.length; guard++) {
      const p = at.get(cur)

      if (p !== undefined) {
        pos = p
        break
      }

      const up = idom.get(cur)

      if (up === undefined || up === cur) break

      cur = up
    }

    owner.set(id, pos)
  }

  return { spine, owner }
}

/** How many stages a flow of `steps` steps is cut into, at best. */
export function idealStageCount(steps: number): number {
  if (steps < 12) return 1

  const k = Math.round(steps / 9)

  return Math.max(steps >= 24 ? 4 : 2, Math.min(MAX_STAGES, k))
}

interface IsIdentifyInput {
  node: StageNode | undefined
  index: number
  spine: readonly StageNode[]
}

function isIdentify({ node, index, spine }: IsIdentifyInput): boolean {
  if (!node || node.type !== "SUBGRAPH") return false

  // A reused flow that starts the conversation: nothing has been asked or done before it.
  return spine
    .slice(0, index)
    .every((n) => !QUESTIONS.has(n.type) && !(n.type === "ACT" && n.business))
}

/** The flow's stages, suggested from its structure (no ids are ever shown: names only). */
export function suggestStages(graph: StageGraph): Stage[] {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]))
  const { spine, owner } = owners(graph)
  const unreached = graph.nodes.flatMap((n) => (owner.get(n.id) === -1 ? [n.id] : []))
  const m = spine.length
  const stages: Stage[] = []

  if (m > 0) {
    const weight = Array<number>(m).fill(0)

    for (const [, p] of owner) if (p >= 0) weight[p] = (weight[p] ?? 0) + 1

    const total = weight.reduce((a, b) => a + b, 0)
    const cuts = bestCuts({ graph, spine, owner, weight, total, byId })
    const bounds = [0, ...cuts, m]

    for (let s = 0; s + 1 < bounds.length; s++) {
      const members = new Set(
        spine.slice(bounds[s], bounds[s + 1]).map((_, k) => defined(bounds[s], "bounds[s]") + k),
      )
      const nodes = flowOrder(
        graph,
        graph.nodes.flatMap((n) => (members.has(owner.get(n.id) ?? -2) ? [n.id] : [])),
      )

      stages.push({ id: `stage_${s + 1}`, title: "", nodes })
    }
  }

  if (unreached.length)
    stages.push({ id: `stage_${stages.length + 1}`, title: UNREACHED_TITLE, nodes: unreached })

  return nameStages(stages, graph)
}

interface BestCutsInput {
  graph: StageGraph
  spine: readonly string[]
  owner: ReadonlyMap<string, number>
  weight: readonly number[]
  total: number
  byId: ReadonlyMap<string, StageNode>
}

/** The cuts (indexes into the main path where a new stage starts) that cost least. */
function bestCuts({ graph, spine, owner, weight, total, byId }: BestCutsInput): number[] {
  const m = spine.length
  const ideal = Math.min(idealStageCount(total), m)

  if (ideal <= 1) return []

  const nodes = spine.map((id) => defined(byId.get(id), "byId.get(id)"))
  // What a cut before spine[c] costs: lines crossing it (forward ones more than loops back),
  // less what purpose changes there earn.
  const cutCost = Array<number>(m + 1).fill(0)
  const pos = (id: string) => owner.get(id) ?? -1

  for (let c = 1; c < m; c++) {
    let forward = 0
    let back = 0

    for (const e of graph.edges) {
      const a = pos(e.source)
      const b = pos(e.target)

      if (a < 0 || b < 0) continue

      if (a < c && b >= c) forward++
      else if (b < c && a >= c) back++
    }

    // Where branches rejoin: more than one line arrives, and none passes over the cut.
    const arriving = graph.edges.filter(
      (e) => e.target === spine[c] && pos(e.source) >= 0 && pos(e.source) < c,
    ).length
    const rejoin = forward === arriving && arriving > 1 ? REJOIN_BONUS : 0

    cutCost[c] = Math.max(0, forward - 1) + 0.4 * back - bonus(c, nodes) - rejoin
  }

  const prefix = [0]

  for (const w of weight)
    prefix.push(defined(prefix[prefix.length - 1], "prefix[prefix.length - 1]") + w)

  const lo = Math.max(2, ideal - 1)
  const hi = Math.min(MAX_STAGES, ideal + 1, m)
  let best: { cost: number; cuts: number[] } | null = null

  for (let k = lo; k <= hi; k++) {
    const target = total / k
    // dp[j][i]: least cost of cutting spine[0..i) into j stages.
    const dp: number[][] = Array.from({ length: k + 1 }, () => Array<number>(m + 1).fill(Infinity))
    const from: number[][] = Array.from({ length: k + 1 }, () => Array<number>(m + 1).fill(-1))

    defined(dp[0], "dp[0]")[0] = 0

    for (let j = 1; j <= k; j++)
      for (let i = j; i <= m; i++)
        for (let p = j - 1; p < i; p++) {
          const prev = defined(defined(dp[j - 1], "dp[j - 1]")[p], "dp[j - 1][p]")

          if (!Number.isFinite(prev)) continue

          const cost =
            prev +
            sizeCost({
              w: defined(prefix[i], "prefix[i]") - defined(prefix[p], "prefix[p]"),
              target,
            }) +
            (p > 0 ? defined(cutCost[p], "cutCost[p]") : 0)

          if (cost < defined(defined(dp[j], "dp[j]")[i], "dp[j][i]") - 1e-9) {
            defined(dp[j], "dp[j]")[i] = cost
            defined(from[j], "from[j]")[i] = p
          }
        }

    const cost = defined(defined(dp[k], "dp[k]")[m], "dp[k][m]") + K_COST * Math.abs(k - ideal)

    if (!Number.isFinite(cost)) continue

    if (!best || cost < best.cost - 1e-9) {
      const cuts: number[] = []

      for (let j = k, i = m; j > 0; j--) {
        const p = defined(defined(from[j], "from[j]")[i], "from[j][i]")

        if (p > 0) cuts.unshift(p)

        i = p
      }

      best = { cost, cuts }
    }
  }

  return best?.cuts ?? []
}

interface SizeCostInput {
  w: number
  target: number
}

/**
 * What a stage of weight `w` costs. Small stages cost (a stage of one or two steps hardly helps),
 * and so do stages far larger than an even share `target`; sizes in between are free, so cuts fall
 * where the flow changes purpose.
 */
function sizeCost({ w, target }: SizeCostInput): number {
  return (
    (w < MIN_STAGE ? SIZE_COST * (MIN_STAGE - w) : 0) +
    (w > 2 * target ? (w - 2 * target) / target : 0)
  )
}

/** What a cut before `nodes[c]` earns for falling where the flow changes purpose. */
function bonus(c: number, nodes: readonly StageNode[]): number {
  const before = defined(nodes[c - 1], "nodes[c - 1]")
  const at = defined(nodes[c], "nodes[c]")
  let earned = 0

  // An identify flow is a stage of its own: what follows starts the next one.
  if (isIdentify({ node: before, index: c - 1, spine: nodes })) earned += 4.5

  if (isIdentify({ node: at, index: c, spine: nodes })) earned += 1

  // A yes/no go-ahead closes what led up to it.
  if (before.type === "CONFIRM") earned += 1

  // Questions that choose what to do start a stage.
  if (QUESTIONS.has(at.type) && !QUESTIONS.has(before.type) && !REPLIES.has(before.type))
    earned += 0.5

  // Closing: the first step that is not bookkeeping after the last action or wait.
  const lastAct = lastIndex(
    nodes,
    (n) => (n.type === "ACT" && n.business === true) || WAITS.has(n.type),
  )

  if (lastAct >= 0 && c > lastAct) {
    const first = nodes.findIndex((n, i) => i > lastAct && !DATA.has(n.type))

    if (first === c) earned += 2
  }

  // An action with its run-up: the first business action's stage starts after the questions.
  return earned
}

function lastIndex<T>(list: readonly T[], test: (item: T) => boolean): number {
  for (let i = list.length - 1; i >= 0; i--) if (test(defined(list[i], "list[i]"))) return i

  return -1
}

/** `ids` in the order a walk of the flow from the start meets them (then the rest, as given). */
function flowOrder(graph: StageGraph, ids: readonly string[]): string[] {
  const wanted = new Set(ids)
  const out = new Map<string, string[]>()

  for (const e of graph.edges) pushTo({ lists: out, key: e.source, value: e.target })

  const order: string[] = []
  const seen = new Set<string>()
  const queue = graph.entry !== null ? [graph.entry] : []

  if (graph.entry !== null) seen.add(graph.entry)

  for (let at = queue.shift(); at !== undefined; at = queue.shift()) {
    if (wanted.has(at)) order.push(at)

    for (const next of out.get(at) ?? [])
      if (!seen.has(next)) {
        seen.add(next)
        queue.push(next)
      }
  }

  for (const id of ids) if (!order.includes(id)) order.push(id)

  return order
}

const lower = (s: string) => (s ? s.charAt(0).toLowerCase() + s.slice(1) : s)
const bare = (name: string) =>
  name.replace(/^(Look up|Do|Ask|Tell|Reply|Finish|Decide):\s*/i, "").trim()

interface StageTitleInput {
  nodes: readonly StageNode[]
  spine: ReadonlySet<string>
  last: boolean
}

/** A stage's plain name from its steps (main-path steps first, in order). */
export function stageTitle({ nodes, spine, last }: StageTitleInput): string {
  const main = nodes.filter((n) => spine.has(n.id))
  const all = main.length ? main : nodes
  const identify = all.find((n, i) => isIdentify({ node: n, index: i, spine: all }))

  if (identify) return clip(identify.name)

  const acts = all.filter((n) => n.type === "ACT" && n.business)
  const wait = all.find((n) => n.type === "WAIT_EVENT")

  if (acts.length) {
    const act = bare(defined(acts[0], "acts[0]").name)
    const withWait = wait ? `${act} and ${lower(bare(wait.name))}` : act

    return clip(withWait.length <= TITLE_MAX ? withWait : `${act} and wait`)
  }

  const closing = all.some(
    (n) => n.type === "SUBGRAPH" || REPLIES.has(n.type) || n.type === "CONFIRM",
  )

  if (last && closing) return "Confirm and wrap up"

  // What the stage does, in the steps' own words: its look-ups first (business ones before the
  // engine's own), then reading, deciding, other flows and actions; a question is "ask".
  const doing = all
    .flatMap((n, i) => {
      const r = leadRank(n)

      return r < 9 ? [{ n, i, r }] : []
    })
    .toSorted((p, q) => p.r - q.r || p.i - q.i)
  const picked: { text: string; i: number }[] = []

  for (const { n, i } of doing) {
    const asks = QUESTIONS.has(n.type)
    const text = namePart(n, asks)

    if (picked.some((p) => p.text === text)) continue

    // One question is enough of a name part.
    if (asks && picked.some((p) => p.text.endsWith("the customer"))) continue

    picked.push({ text, i })

    if (picked.length === 2) break
  }

  if (picked.length === 0) return clip(bare(all[0]?.name ?? "Steps"))

  const [first, second] = picked.toSorted((p, q) => p.i - q.i)
  const both = second
    ? `${defined(first, "first").text} and ${lower(second.text)}`
    : defined(first, "first").text

  return clip(both.length <= TITLE_MAX ? both : defined(picked[0], "picked[0]").text)
}

/** How well a kind of step names its stage (lower first; look-ups and questions apart). */
const LEAD_RANK = {
  EXTRACT: 2,
  DECIDE: 3,
  SUBGRAPH: 4,
  ACT: 5,
  WAIT_EVENT: 5,
} satisfies Record<string, number>

/** How well a step names its stage; 9 when it does not name it at all. */
function leadRank(n: StageNode): number {
  if (n.type === "FETCH") return n.business ? 0 : 1

  return lookup(LEAD_RANK, n.type) ?? (QUESTIONS.has(n.type) ? 6 : 9)
}

/** The words a step adds to its stage's name: a question is "ask", else its own bare name. */
function namePart(n: StageNode, asks: boolean): string {
  if (!asks) return bare(n.name)

  return n.type === "CONFIRM" ? "Confirm with the customer" : "Ask the customer"
}

function clip(title: string): string {
  title = title.charAt(0).toUpperCase() + title.slice(1)
  const t = title.trim() || "Steps"

  return t.length <= TITLE_MAX ? t : `${t.slice(0, TITLE_MAX - 1).trimEnd()}…`
}

/** Stages with their names filled in (those still unnamed), unique among themselves. */
function nameStages(stages: readonly Stage[], graph: StageGraph): Stage[] {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]))
  const spine = new Set(graph.spine)
  const flowStages = stages.filter((s) => s.title !== UNREACHED_TITLE)
  const single = flowStages.length === 1 ? defined(flowStages[0], "flowStages[0]").id : null
  const taken = new Set<string>()

  return stages.map((s) => {
    let title =
      (s.id === single && !s.title ? ONE_STAGE_TITLE : s.title) ||
      stageTitle({
        nodes: s.nodes.flatMap((id) => {
          const node = byId.get(id)

          return node ? [node] : []
        }),
        spine,
        last: s === flowStages[flowStages.length - 1] && flowStages.length > 1,
      })
    const base = title

    for (let n = 2; taken.has(title.toLowerCase()); n++) title = `${base} (${n})`

    taken.add(title.toLowerCase())

    return { ...s, title }
  })
}

/**
 * The stages to show: the author's saved ones when there are any, else the suggestion. Saved
 * stages keep their names and order; a step that no longer exists is dropped, a stage left
 * empty is dropped, and a step no saved stage holds (added since) joins the stage of the step
 * that dominates it (else the suggestion's stage of a step in it, else the last stage).
 */
export function resolveStages(
  saved: readonly Stage[] | null | undefined,
  graph: StageGraph,
): Stage[] {
  const suggested = suggestStages(graph)

  if (!saved || saved.length === 0) return suggested

  const flow = new Set(graph.nodes.flatMap((n) => (graph.endings.has(n.id) ? [] : [n.id])))
  const taken = new Set<string>()
  const stages = saved.map((s) => ({
    id: s.id,
    title: s.title,
    nodes: s.nodes.filter((id) => {
      if (!flow.has(id) || taken.has(id)) return false

      taken.add(id)

      return true
    }),
  }))
  const missing = graph.nodes.flatMap((n) => (flow.has(n.id) && !taken.has(n.id) ? [n.id] : []))

  if (missing.length) {
    const ids = graph.nodes.map((n) => n.id)
    const idom = dominators({ nodeIds: ids, edges: graph.edges, entry: graph.entry })
    const stageOf = new Map<string, number>()

    stages.forEach((s, i) => s.nodes.forEach((id) => stageOf.set(id, i)))

    for (const id of missing) {
      let cur: string | undefined = idom.get(id)
      let into: number | undefined

      for (let guard = 0; cur !== undefined && guard <= ids.length; guard++) {
        into = stageOf.get(cur)

        if (into !== undefined) break

        const up = idom.get(cur)

        if (up === cur) break

        cur = up
      }

      const index = into ?? Math.max(0, stages.length - 1)

      if (stages.length === 0)
        stages.push({ id: "stage_1", title: suggested[0]?.title ?? "Steps", nodes: [] })

      defined(stages[index], "stages[index]").nodes.push(id)
      stageOf.set(id, index)
    }
  }

  return stages.filter((s) => s.nodes.length > 0)
}

/** Node id → its stage's id. */
export function stageIndex(stages: readonly Stage[]): Map<string, string> {
  const out = new Map<string, string>()

  for (const s of stages) for (const id of s.nodes) out.set(id, s.id)

  return out
}

/** Whether two lists of stages say the same (ids, names, members in order). */
export function sameStages(a: readonly Stage[], b: readonly Stage[]): boolean {
  if (a.length !== b.length) return false

  return a.every(
    (s, i) =>
      s.id === defined(b[i], "b[i]").id &&
      s.title === defined(b[i], "b[i]").title &&
      s.nodes.length === defined(b[i], "b[i]").nodes.length &&
      s.nodes.every((n, k) => n === defined(b[i], "b[i]").nodes[k]),
  )
}

interface RenameStageInput {
  stages: readonly Stage[]
  id: string
  title: string
}

// --- the author's edits (pure; the canvas saves the result in `layout.stages`) -------------

/** Rename a stage; a blank name keeps the old one. */
export function renameStage({ stages, id, title }: RenameStageInput): Stage[] {
  const t = title.replace(/\s+/g, " ").trim()

  return stages.map((s) => (s.id === id ? { ...s, title: t || s.title } : s))
}

interface MoveToStageInput {
  stages: readonly Stage[]
  nodeId: string
  stageId: string
}

/** Move one step into another stage (at its end). A stage left empty goes. */
export function moveToStage({ stages, nodeId, stageId }: MoveToStageInput): Stage[] {
  if (!stages.some((s) => s.id === stageId)) return [...stages]

  return stages.flatMap((s) => {
    const nodes = s.nodes.filter((n) => n !== nodeId)

    if (s.id === stageId) return [{ ...s, nodes: [...nodes, nodeId] }]

    return nodes.length > 0 ? [{ ...s, nodes }] : []
  })
}

/** A fresh stage id, not in `stages`. */
export function newStageId(stages: readonly Stage[]): string {
  const ids = new Set(stages.map((s) => s.id))
  let n = stages.length + 1

  while (ids.has(`stage_${n}`)) n++

  return `stage_${n}`
}

interface SplitStageInput {
  stages: readonly Stage[]
  stageId: string
  atNode: string
  order: (id: string) => number
}

/**
 * Split a stage before `atNode`: the steps that come before it in `order` (top to bottom on the
 * canvas, or flow order) stay, it and the rest form a new stage right after, "<name> (2)".
 */
export function splitStage({ stages, stageId, atNode, order }: SplitStageInput): Stage[] {
  const index = stages.findIndex((s) => s.id === stageId)
  const stage = stages[index]

  if (!stage || !stage.nodes.includes(atNode)) return [...stages]

  const at = order(atNode)
  const first = stage.nodes.filter((n) => order(n) < at)
  const rest = stage.nodes.filter((n) => order(n) >= at)

  if (first.length === 0 || rest.length === 0) return [...stages]

  const titles = new Set(stages.map((s) => s.title.toLowerCase()))
  let title = `${stage.title} (2)`

  for (let n = 3; titles.has(title.toLowerCase()); n++) title = `${stage.title} (${n})`

  const out = [...stages]

  out.splice(index, 1, { ...stage, nodes: first }, { id: newStageId(stages), title, nodes: rest })

  return out
}

/** Merge a stage with the one after it (the first keeps its name). */
export function mergeWithNext(stages: readonly Stage[], stageId: string): Stage[] {
  const index = stages.findIndex((s) => s.id === stageId)
  const next = stages[index + 1]

  if (index < 0 || !next) return [...stages]

  const out = [...stages]

  out.splice(index, 2, {
    ...defined(stages[index], "stages[index]"),
    nodes: [...defined(stages[index], "stages[index]").nodes, ...next.nodes],
  })

  return out
}

/** "2 questions · 3 look-ups · 1 action": what a stage's steps do, for its card. */
export function stageSummary(nodes: readonly StageNode[]): string {
  // What does the most first: actions and waits, then questions and look-ups.
  const counts: [string, string, number][] = [
    ["action", "actions", nodes.filter((n) => n.type === "ACT").length],
    ["wait", "waits", nodes.filter((n) => WAITS.has(n.type) || n.type === "HANDOFF").length],
    ["question", "questions", nodes.filter((n) => QUESTIONS.has(n.type)).length],
    ["look-up", "look-ups", nodes.filter((n) => n.type === "FETCH").length],
    ["flow", "flows", nodes.filter((n) => n.type === "SUBGRAPH").length],
    ["reply", "replies", nodes.filter((n) => REPLIES.has(n.type)).length],
    [
      "decision",
      "decisions",
      nodes.filter((n) => n.type === "BRANCH" || n.type === "DECIDE").length,
    ],
  ]
  const parts = counts.flatMap(([one, many, c]) => {
    if (c === 0) return []

    const word = c === 1 ? one : many

    return [`${c} ${word}`]
  })

  return parts.slice(0, 3).join(" · ") || `${nodes.length} ${nodes.length === 1 ? "step" : "steps"}`
}
