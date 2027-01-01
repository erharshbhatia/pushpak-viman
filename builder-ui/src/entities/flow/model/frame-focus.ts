import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { hasNode, specNodes } from "./spec"

/** Frame prefixes name graphs; the root canvas selects the card that enters that graph. */
export function rootCanvasNode(path: string, spec: JsonObject): string {
  if (hasNode(spec, path)) return path

  const frame = defined(path.split("/")[0], 'path.split("/")[0]')

  if (!path.includes("/")) return path

  return (
    specNodes(spec).find(
      (node) =>
        node.type === "SUBGRAPH" && node.graph !== null && node.graph.split("@")[0] === frame,
    )?.id ?? frame
  )
}
