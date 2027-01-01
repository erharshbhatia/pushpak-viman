import { edgeRefFromId, rootCanvasNode, hasNode } from "@/entities/flow"
import type { Diagnosis, Fix } from "@/shared/api/builder/diagnosis"
import { routes } from "@/shared/config/routes"
import type { JsonObject } from "@/shared/lib/json"

import { readRoute } from "./read"

interface DiagnosisCanvasLinkInput {
  graphId: string
  spec: JsonObject
  diagnosis: Diagnosis
  fix?: Fix
}

/** The canvas page focused on the diagnosis's card with its route drawn, or null when none fits. */
export function diagnosisCanvasLink({
  graphId,
  spec,
  diagnosis,
  fix,
}: DiagnosisCanvasLinkInput): string | null {
  const edge = fix?.target.edge ?? diagnosis.step?.taken_edge ?? diagnosis.step?.expected_edge
  const resolves = (node: string) => hasNode(spec, rootCanvasNode(node, spec))
  const validEdge = (id: string) => {
    const e = edgeRefFromId(id)

    return !!e && resolves(e.source) && resolves(e.target)
  }
  const rawRoute = diagnosis.route ?? (edge ? { planned: [edge], taken: [], diverged_at: 0 } : null)
  const route =
    rawRoute && [...rawRoute.planned, ...rawRoute.taken].some(validEdge)
      ? {
          ...rawRoute,
          planned: rawRoute.planned.filter(validEdge),
          taken: rawRoute.taken.filter(validEdge),
        }
      : null
  const node =
    fix?.target.node ??
    diagnosis.step?.node ??
    (edge ? edgeRefFromId(edge)?.source : null) ??
    edgeRefFromId(route?.taken[0] ?? route?.planned[0] ?? "")?.source

  if ((!node || !resolves(node)) && !route) return null

  const params = new URLSearchParams({ canvas: "flow" })

  if (node && resolves(node)) params.set("focus", rootCanvasNode(node, spec))

  if (route) params.set("diagnosisRoute", JSON.stringify(route))

  return `${routes.draft(graphId)}?${params}`
}

/** The route a canvas link carries (`?diagnosisRoute=`), or null when missing or unreadable. */
export function diagnosisRouteParam(value: string | null) {
  if (!value || value.length > 100000) return null

  try {
    return readRoute(JSON.parse(value))
  } catch {
    return null
  }
}
