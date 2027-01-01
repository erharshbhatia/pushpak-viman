import type { GraphOverview } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

/**
 * What a test chat talks to:
 *
 * - `orchestrator`: the main orchestrator over `/v1/chat`. It routes by intent to the active
 *   version of each root graph, as a customer would see it.
 * - `version`: one stored version of a graph, root or subgraph, active or not, retired too.
 * - `draft`: a graph's draft, at its saved revision.
 *
 * `version` and `draft` run in a preview session: their own isolated world on mock systems,
 * never production and never through activation (`transport.ts`, `preview/`).
 */
export type ChatTarget =
  | { kind: "orchestrator" }
  | { kind: "version"; graphId: string; version: number }
  | { kind: "draft"; graphId: string }

export type ChatTargetKind = ChatTarget["kind"]

/** What the Test chat page offers, in the picker's order. */
export const TARGET_KINDS = [
  "version",
  "draft",
  "orchestrator",
] as const satisfies readonly ChatTargetKind[]

export const TARGET_KIND_LABELS: Record<(typeof TARGET_KINDS)[number], string> = {
  version: "with a saved version (test chat)",
  draft: "with your changes (test chat)",
  orchestrator: "with the live workflows",
}

export const ORCHESTRATOR = { kind: "orchestrator" } as const satisfies ChatTarget

/** The query string of a target (`/chat?…`); `parseTarget` reads it back. */
export function targetQuery(target: ChatTarget): string {
  const params = new URLSearchParams({ target: target.kind })

  if (target.kind === "version") {
    params.set("graph", target.graphId)
    params.set("version", String(target.version))
  }

  if (target.kind === "draft") params.set("graph", target.graphId)

  return params.toString()
}

/** The target in a `/chat` query; anything missing or malformed is the orchestrator. */
export function parseTarget(params: URLSearchParams): ChatTarget {
  const graphId = params.get("graph")?.trim() || null
  const kind = params.get("target")

  if (kind === "version" && graphId) {
    const raw = params.get("version") ?? ""
    const version = /^\d+$/.test(raw) ? Number(raw) : 0

    if (version >= 1) return { kind: "version", graphId, version }
  }

  if (kind === "draft" && graphId) return { kind: "draft", graphId }

  return ORCHESTRATOR
}

/**
 * A test chat with the first live root workflow (else the first root workflow, else the first
 * graph) at its live version, else its newest; its draft when it has no version, null when there
 * are no graphs.
 */
export function defaultTestTarget(
  graphs: readonly GraphOverview[],
): Extract<ChatTarget, { kind: "version" | "draft" }> | null {
  if (graphs.length === 0) return null

  const roots = graphs.filter((g) => g.kind === "ROOT")
  const graph = roots.find((g) => g.active !== null) ?? roots[0] ?? defined(graphs[0], "graphs[0]")
  const version = graph.active ?? Math.max(...graph.versions.map((v) => v.version))

  return Number.isFinite(version) && version >= 1
    ? { kind: "version", graphId: graph.graph_id, version }
    : { kind: "draft", graphId: graph.graph_id }
}
