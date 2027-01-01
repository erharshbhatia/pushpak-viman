/** Where a stored version sits for its workflow, and the words and badge tone for it. Pure. */
import type { GraphOverview, VersionSummary } from "@/shared/api/builder/dto"

/** A version's place: live, ready (newer than live), previous, retired, or available (a reusable part). */
export type VersionGroup = "live" | "ready" | "previous" | "retired" | "available"

/** The label on a version row and the badge tone it gets. */
export interface GroupLook {
  label: string
  tone: "success" | "brand" | "neutral" | "muted"
}

export const GROUP_LOOK = {
  live: { label: "Live", tone: "success" },
  ready: { label: "Ready, not live", tone: "brand" },
  previous: { label: "Previous", tone: "neutral" },
  retired: { label: "Retired", tone: "muted" },
  available: { label: "Available", tone: "brand" },
} as const satisfies Record<VersionGroup, GroupLook>

/**
 * Where a version sits: retired; else available for a reusable part; else live, ready (newer than
 * live, or nothing is live) or previous.
 */
export function versionGroup(
  graph: Pick<GraphOverview, "active" | "kind">,
  v: Pick<VersionSummary, "version" | "status">,
): VersionGroup {
  if (v.status === "RETIRED") return "retired"

  if (graph.kind === "SUBGRAPH") return "available"

  if (graph.active === v.version) return "live"

  return graph.active === null || v.version > graph.active ? "ready" : "previous"
}
