/**
 * Rows for the "rows" layout: the main path cut into `k` consecutive pieces, each row holding
 * its piece of the main path plus every step that piece dominates (its branches). Cuts are
 * placed to balance the rows and to cut as few lines as possible (each cut line becomes a jump
 * marker). Titles come from the builder's stage namer. Pure.
 */
import { dominators, stageTitle, type Stage, type StageEdge, type StageNode } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

/** The flow as rows read it: steps, lines between them, the start, main path and endings. */
export interface RowGraph {
  nodes: StageNode[]
  edges: StageEdge[]
  entry: string
  spine: string[]
  endings: ReadonlySet<string>
}

const CUT_COST = 4

interface RowCostInput {
  i: number
  j: number
}

/** The main path cut into `k` rows of about equal weight, each with the steps it dominates. */
export function balancedRows(graph: RowGraph, k: number): Stage[] {
  const ids = graph.nodes.map((n) => n.id)
  const spine = graph.spine.filter((id) => !graph.endings.has(id))
  const m = spine.length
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

  const rowsWanted = Math.max(1, Math.min(k, m))
  const weight = Array<number>(m).fill(0)

  for (const p of owner.values()) if (p >= 0) weight[p] = (weight[p] ?? 0) + 1

  // cutCost[c]: lines between owners on both sides of a cut before spine index c.
  const cutLines = Array<number>(m + 1).fill(0)

  for (const e of graph.edges) {
    const a = owner.get(e.source)
    const b = owner.get(e.target)

    if (a === undefined || b === undefined || a < 0 || b < 0 || a === b) continue

    // The main path's own line between neighbours wraps; it costs nothing.
    if (Math.abs(a - b) === 1 && at.get(e.source) === a && at.get(e.target) === b) continue

    for (let c = Math.min(a, b) + 1; c <= Math.max(a, b); c++) cutLines[c] = (cutLines[c] ?? 0) + 1
  }

  const prefix = [0]

  for (const w of weight)
    prefix.push(defined(prefix[prefix.length - 1], "prefix[prefix.length - 1]") + w)

  const total = defined(prefix[m], "prefix[m]")
  const ideal = total / rowsWanted
  const rowCost = ({ i, j }: RowCostInput) => {
    const w = defined(prefix[j], "prefix[j]") - defined(prefix[i], "prefix[i]")

    return ((w - ideal) * (w - ideal)) / Math.max(1, ideal)
  }
  // best[r][j]: the first j spine steps in r rows.
  const best: number[][] = Array.from({ length: rowsWanted + 1 }, () =>
    Array<number>(m + 1).fill(Infinity),
  )
  const from: number[][] = Array.from({ length: rowsWanted + 1 }, () =>
    Array<number>(m + 1).fill(-1),
  )

  defined(best[0], "best[0]")[0] = 0

  for (let r = 1; r <= rowsWanted; r++) {
    for (let j = r; j <= m; j++) {
      for (let i = r - 1; i < j; i++) {
        const prev = defined(defined(best[r - 1], "best[r - 1]")[i], "best[r - 1][i]")

        if (!Number.isFinite(prev)) continue

        const cost =
          prev + rowCost({ i, j }) + (i > 0 ? CUT_COST * defined(cutLines[i], "cutLines[i]") : 0)

        if (cost < defined(defined(best[r], "best[r]")[j], "best[r][j]")) {
          defined(best[r], "best[r]")[j] = cost
          defined(from[r], "from[r]")[j] = i
        }
      }
    }
  }

  const bounds = [m]

  for (let r = rowsWanted, j = m; r > 0; r--) {
    j = defined(defined(from[r], "from[r]")[j], "from[r][j]")
    bounds.unshift(j)
  }

  const byId = new Map(graph.nodes.map((n) => [n.id, n]))
  const spineSet = new Set(graph.spine)
  const stages: Stage[] = []

  for (let r = 0; r + 1 < bounds.length; r++) {
    const lo = defined(bounds[r], "bounds[r]")
    const hi = defined(bounds[r + 1], "bounds[r + 1]")
    const nodes = ids.filter((id) => {
      const p = owner.get(id)

      return p !== undefined && p >= lo && p < hi
    })

    stages.push({
      id: `row${r}`,
      title: stageTitle({
        nodes: nodes.map((id) => defined(byId.get(id), "byId.get(id)")),
        spine: spineSet,
        last: r + 2 === bounds.length && bounds.length > 2,
      }),
      nodes,
    })
  }

  const unreached = ids.filter((id) => owner.get(id) === -1)

  if (unreached.length)
    stages.push({ id: "unreached", title: "Not reached from the start", nodes: unreached })

  return stages
}

/** Rows that follow the stages: each row holds part of one stage, never two. */
export interface StageRow {
  row: Stage
  /** The stage the row is part of. */
  stageId: string
}

interface StageRowsInput {
  graph: RowGraph
  stages: readonly Stage[]
  maxSteps: number
}

/**
 * The stages as rows: a stage of more than `maxSteps` steps wraps over several rows, cut as
 * `balancedRows` cuts the whole flow (along its own part of the main path, the fewest lines cut),
 * so a long stage reads on like a paragraph instead of one very wide row. Pure.
 */
export function stageRows({ graph, stages, maxSteps }: StageRowsInput): StageRow[] {
  const out: StageRow[] = []

  for (const stage of stages) {
    const k = Number.isFinite(maxSteps) ? Math.ceil(stage.nodes.length / Math.max(1, maxSteps)) : 1
    const parts = k > 1 ? partsOf({ graph, stage, k }) : [stage.nodes]

    parts.forEach((nodes, j) =>
      out.push({
        row: { id: j === 0 ? stage.id : `${stage.id}~${j}`, title: stage.title, nodes },
        stageId: stage.id,
      }),
    )
  }

  return out
}

interface PartsOfInput {
  graph: RowGraph
  stage: Stage
  k: number
}

/**
 * One stage cut into up to `k` rows (steps only reached from outside it get a row of their own).
 */
function partsOf({ graph, stage, k }: PartsOfInput): string[][] {
  const members = new Set(stage.nodes)
  const spine = graph.spine.filter((id) => members.has(id))
  const entry = spine[0] ?? defined(stage.nodes[0], "stage.nodes[0]")
  const sub: RowGraph = {
    nodes: graph.nodes.filter((n) => members.has(n.id)),
    edges: graph.edges.filter((e) => members.has(e.source) && members.has(e.target)),
    entry,
    spine: spine.length ? spine : [entry],
    endings: graph.endings,
  }

  return balancedRows(sub, k).flatMap((r) => (r.nodes.length > 0 ? [r.nodes] : []))
}
