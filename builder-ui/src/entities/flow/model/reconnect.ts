import type { OutgoingLabel } from "./outgoing"

/** An edge into a node: the node it leaves and its exit label. */
export interface IncomingEdge {
  /** Canvas id of the node the edge leaves. */
  source: string
  /** Its edge label (`next`, `yes`, a switch case). */
  label: string
}

interface RetargetInput {
  labels: readonly OutgoingLabel[]
  from: string
  to: string
}

/** A node's outgoing labels with every target `from` replaced by `to`. */
export function retarget({ labels, from, to }: RetargetInput): OutgoingLabel[] {
  return labels.map((group) => ({
    ...group,
    targets: group.targets.map((t) => (t.to === from ? { ...t, to } : t)),
  }))
}
