/**
 * Safe connections on the canvas: a line dropped on an exit that already
 * has one never becomes `next: [{to: a}, {to: b}]` (a list without conditions, which the engine
 * rejects and whose first entry silently wins). The author chooses: replace the target, or add
 * a condition (a guarded list: the new target under a condition still to set, the old one as
 * "otherwise"). Pure: works on canvas edges, through the same outgoing model the edge editor uses.
 */
import type { CanvasEdge } from "@/entities/flow/model/canvas-node"

import { addBranch, type OutgoingLabel } from "./outgoing"

/** What to do when a line lands on an exit in use: replace its target, or add a condition. */
export type ConnectChoice = "replace" | "condition"

/** An edge drawn by hand onto an exit that is already used: what the author must decide. */
export interface DoubleTarget {
  source: string
  label: string
  /** The new target. */
  target: string
  /** Where the exit goes now (first target). */
  current: string
}

/** Hand-drawn edges split: those to keep, those to ask about, and how many repeats were dropped. */
export interface HeldEdges<E extends CanvasEdge> {
  kept: E[]
  held: DoubleTarget[]
  dropped: number
}

interface ConnectLabelsInput {
  labels: readonly OutgoingLabel[]
  label: string
  target: string
  choice: ConnectChoice
}

/**
 * `labels` with exit `label` connected to `target`, as `choice` says when that exit is in use.
 */
export function connectLabels({
  labels,
  label,
  target,
  choice,
}: ConnectLabelsInput): OutgoingLabel[] {
  const group = labels.find((g) => g.label === label)

  if (!group || group.targets.length === 0) {
    const rest = labels.filter((g) => g.label !== label)

    return [...rest, { label, form: "single", targets: [{ to: target }] }]
  }

  if (choice === "replace") {
    return labels.map((g) =>
      g.label === label ? { label, form: "single", targets: [{ to: target }] } : g,
    )
  }

  if (group.targets.some((t) => t.to === target)) return [...labels]

  return addBranch({ labels: [...labels], label, to: target })
}
