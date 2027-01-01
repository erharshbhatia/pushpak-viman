/**
 * A palette item's tooltip: the type and the friendly purpose, then on its own
 * line which exits the type takes. A tooltip only, never node data. Used by the flow canvas's
 * `Palette.tsx`. Pure.
 */
import type { NodeTypeInfo } from "@/entities/flow/model/catalog"
import { paletteDescription } from "@/entities/flow/model/catalog-friendly"

/** A node type's palette caption: which edges it takes, in a few words. */
export function paletteCaption(info: NodeTypeInfo): string {
  const edges = edgesCaption(info)

  return info.runnable ? edges : `No executor in this engine release; ${edges}`
}

/** Which edges a node type takes, in a few words. */
function edgesCaption(info: NodeTypeInfo): string {
  if (info.traits.includes("sink")) return "ends the graph (no edges)"

  if (info.any_label) return "edges: one per outcome of the graph it calls"

  return `edges: ${info.required_edges.join(", ")}`
}

/** The whole tooltip: "<TYPE> · <purpose>" and the caption on the next line. */
export function paletteTip(info: NodeTypeInfo): string {
  return `${paletteDescription(info.type)}\n${paletteCaption(info)}`
}
