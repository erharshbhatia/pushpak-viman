/** Which version a copy of a workflow takes, and how each choice reads. Pure. */
import type { GraphOverview } from "@/shared/api/builder/dto"

/** The version a copy takes by default: the live one, else the newest, else the draft. */
export function defaultCopyVersion(graph: GraphOverview | undefined): string {
  if (!graph) return ""

  if (graph.active !== null) return String(graph.active)

  const newest = Math.max(0, ...graph.versions.map((v) => v.version))

  if (newest > 0) return String(newest)

  return graph.draft_revision !== null ? "draft" : ""
}

/** How a version reads: the live one, an earlier one, or the unpublished changes. */
export function versionLabel(graph: GraphOverview, value: string): string {
  if (value === "draft") return "Unpublished changes"

  const version = Number(value)

  if (graph.active === version) return `Live version (${version})`

  return `Version ${version}`
}
