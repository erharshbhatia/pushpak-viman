/**
 * A node's outgoing edges as the edge editor sees them (graph-format §6.2): one entry per edge
 * label, either a plain target (`label: target`) or a guarded list (`label: [{when, to}, ...]`,
 * first match wins, the entry without `when` is the else branch). Converts to and from the
 * canvas edges of that node, in order, so `canvasToDocument` writes exactly what the editor
 * shows, and keeps each list entry's other keys (and a stored `when: null`) untouched.
 */

import type { CanvasEdge } from "@/entities/flow/model/canvas-node"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

/** One target of an exit: where it goes, its guard, and the entry's other keys. */
export interface OutgoingTarget {
  /** Canvas id of the target node. */
  to: string
  /**
   * The guard (`when`); `undefined` when the entry has no `when` key, `null` when stored as null.
   */
  when?: JsonValue | undefined
  /** The entry's other keys, written back as they were. */
  extra?: JsonObject
}

/** One exit of a node with its targets: a plain target, or a guarded list. */
export interface OutgoingLabel {
  label: string
  form: "single" | "list"
  targets: OutgoingTarget[]
}

/** The node's outgoing edges grouped by label, in canvas order (= document order). */
export function readOutgoing(nodeId: string, edges: readonly CanvasEdge[]): OutgoingLabel[] {
  const byLabel = new Map<string, OutgoingLabel>()

  for (const e of edges) {
    if (e.source !== nodeId) continue

    const label = e.data?.edgeLabel ?? e.sourceHandle ?? "next"
    const form = e.data?.form ?? "single"
    const group = byLabel.get(label) ?? { label, form, targets: [] }

    if (!byLabel.has(label)) byLabel.set(label, group)

    if (form === "list") group.form = "list"

    const { when, ...extra } = e.data?.entry ?? {}
    const target: OutgoingTarget = { to: e.target }

    if (e.data?.entry && "when" in e.data.entry) target.when = when

    if (Object.keys(extra).length > 0) target.extra = extra

    group.targets.push(target)
  }

  return [...byLabel.values()]
}

/** Whether a guarded-list entry is the else branch (no condition). */
export function isElse(target: OutgoingTarget): boolean {
  return target.when === undefined || target.when === null
}

interface SetTargetInput {
  labels: OutgoingLabel[]
  label: string
  index: number
  to: string
}

// --- edits the edge editor offers (pure; each returns new labels) ------------------------

/** The labels with the target of `label`'s entry at `index` set to `to`. */
export function setTarget({ labels, label, index, to }: SetTargetInput): OutgoingLabel[] {
  return labels.map((g) =>
    g.label === label
      ? { ...g, targets: g.targets.map((t, i) => (i === index ? { ...t, to } : t)) }
      : g,
  )
}

interface SetWhenInput {
  labels: OutgoingLabel[]
  label: string
  index: number
  when: string | null
}

/** The labels with the guard of `label`'s entry at `index` set to `when`. */
export function setWhen({ labels, label, index, when }: SetWhenInput): OutgoingLabel[] {
  return labels.map((g) =>
    g.label === label
      ? { ...g, targets: g.targets.map((t, i) => (i === index ? { ...t, when } : t)) }
      : g,
  )
}

interface AddBranchInput {
  labels: OutgoingLabel[]
  label: string
  to: string
}

/** Add a guarded branch before the else branch (a plain edge becomes a list: branch + else). */
export function addBranch({ labels, label, to }: AddBranchInput): OutgoingLabel[] {
  return labels.map((g) => {
    if (g.label !== label) return g

    if (g.form === "single") {
      const current = g.targets[0]
      const elseTarget: OutgoingTarget[] = current ? [{ ...current, when: undefined }] : []

      return { ...g, form: "list", targets: [{ to, when: "" }, ...elseTarget] }
    }

    const elseAt = g.targets.findIndex(isElse)
    const targets = [...g.targets]

    targets.splice(elseAt < 0 ? targets.length : elseAt, 0, { to, when: "" })

    return { ...g, targets }
  })
}

interface AddElseInput {
  labels: OutgoingLabel[]
  label: string
  to: string
}

/** Add the else branch (an entry without `when`) at the end of a guarded list. */
export function addElse({ labels, label, to }: AddElseInput): OutgoingLabel[] {
  return labels.map((g) =>
    g.label === label ? { ...g, form: "list", targets: [...g.targets, { to }] } : g,
  )
}

interface MoveBranchInput {
  labels: OutgoingLabel[]
  label: string
  index: number
  delta: -1 | 1
}

/** The labels with `label`'s entry at `index` moved one place up (-1) or down (1). */
export function moveBranch({ labels, label, index, delta }: MoveBranchInput): OutgoingLabel[] {
  return labels.map((g) => {
    if (g.label !== label) return g

    const to = index + delta

    if (to < 0 || to >= g.targets.length) return g

    const targets = [...g.targets]
    const [moved] = targets.splice(index, 1)

    if (moved) targets.splice(to, 0, moved)

    return { ...g, targets }
  })
}

interface RemoveBranchInput {
  labels: OutgoingLabel[]
  label: string
  index: number
}

/** Remove one entry; a list left with one unguarded entry stays a list (as authored). */
export function removeBranch({ labels, label, index }: RemoveBranchInput): OutgoingLabel[] {
  return labels.flatMap((g) => {
    if (g.label !== label) return g.targets.length > 0 ? [g] : []

    const targets = g.targets.filter((_, i) => i !== index)

    return targets.length > 0 ? [{ ...g, targets }] : []
  })
}

/** A guarded list of exactly one else entry → a plain `label: target` edge. */
export function simplify(labels: OutgoingLabel[], label: string): OutgoingLabel[] {
  return labels.map((g) => {
    const only = g.targets[0]

    if (g.label !== label || g.targets.length !== 1 || !only || !isElse(only)) return g

    return { label: g.label, form: "single", targets: [{ to: only.to }] }
  })
}

interface AddLabelInput {
  labels: OutgoingLabel[]
  label: string
  to: string
}

/** The labels with a new plain exit `label` to `to`; unchanged when the node has that exit. */
export function addLabel({ labels, label, to }: AddLabelInput): OutgoingLabel[] {
  if (labels.some((g) => g.label === label)) return labels

  return [...labels, { label, form: "single", targets: [{ to }] }]
}

export function removeLabel(labels: OutgoingLabel[], label: string): OutgoingLabel[] {
  return labels.filter((g) => g.label !== label)
}

/** A problem with a guarded list, on the whole exit (`index` null) or on one of its entries. */
export interface BranchProblem {
  label: string
  index: number | null
  message: string
}

/** What is wrong with a guarded list as drawn (shown inline; validation has the final word). */
export function branchProblems(labels: readonly OutgoingLabel[]): BranchProblem[] {
  const problems: BranchProblem[] = []

  for (const g of labels) {
    if (g.form !== "list") continue

    const elseAt = g.targets.findIndex(isElse)

    if (elseAt < 0) {
      problems.push({
        label: g.label,
        index: null,
        message: "no else branch: add one so every case has a target",
      })
    } else if (elseAt < g.targets.length - 1) {
      problems.push({
        label: g.label,
        index: elseAt + 1,
        message: "branches after the else branch never run (first match wins)",
      })
    }

    g.targets.forEach((t, index) => {
      if (typeof t.when === "string" && t.when.trim() === "") {
        problems.push({ label: g.label, index, message: "condition is empty" })
      }
    })
  }

  return problems
}
