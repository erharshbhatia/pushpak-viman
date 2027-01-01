import {
  edgeRefFromId,
  canvasEdgeCandidates,
  visiblePathNode,
  type EdgeLookup,
} from "@/entities/flow"
import type { CanvasHighlight } from "@/entities/flow"
import type { DiagnosisRoute } from "@/shared/api/builder/diagnosis"

import { routeTimeline } from "./diagnosis"

interface WithDiagnosisRouteInput {
  highlight: CanvasHighlight
  route: DiagnosisRoute | null
  exits: EdgeLookup
}

/** The canvas highlight with a diagnosis's planned and taken route, and where they part, marked. */
export function withDiagnosisRoute({
  highlight,
  route,
  exits,
}: WithDiagnosisRouteInput): CanvasHighlight {
  if (!route) return highlight

  const marks = (ids: readonly string[]) =>
    new Set(
      ids.flatMap((id) => {
        const edge = edgeRefFromId(id)

        return edge ? canvasEdgeCandidates(edge, exits) : []
      }),
    )
  const planned = marks(route.planned),
    taken = marks(route.taken)
  const nodes = new Map(highlight.nodes)
  const routeNodes = new Set<string>()

  for (const id of [...route.planned, ...route.taken]) {
    const edge = edgeRefFromId(id)

    if (edge) {
      routeNodes.add(visiblePathNode(edge.source, exits))
      routeNodes.add(visiblePathNode(edge.target, exits))
    }
  }

  const at = routeTimeline({ route }).divergedAt
  const edge = at === null ? null : edgeRefFromId(route.taken[at] ?? route.planned[at] ?? "")

  if (edge)
    nodes.set(visiblePathNode(edge.source, exits), {
      kind: "warning",
      messages: ["The conversation differed from the planned route here."],
    })

  return {
    ...highlight,
    nodes,
    diagnosisRoute: { planned, taken },
    path: { nodes: routeNodes, edges: new Set([...planned, ...taken]) },
  }
}
