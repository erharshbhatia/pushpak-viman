/**
 * What the "Work with" card acts on: your changes or one version, kept in the URL
 * (`?work=draft` or `?work=<version>`) so a reload keeps it. Pure.
 */
import type { GraphOverview, VersionSummary } from "@/shared/api/builder/dto"

/** The query parameter that holds the pick. */
export const WORK_PARAM = "work"

/** Your changes, or a version number. */
export type Work = "draft" | number

/**
 * The pick the URL asks for when the graph has it, else your changes, else the live version,
 * else the newest one; null when there is nothing to work with.
 */
export function pickWork(
  graph: Pick<GraphOverview, "active" | "draft_revision" | "versions">,
  asked: string | null,
): Work | null {
  const hasDraft = graph.draft_revision !== null

  if (asked === "draft" && hasDraft) return "draft"

  const version = graph.versions.find((v) => String(v.version) === asked)

  if (version) return version.version

  if (hasDraft) return "draft"

  return graph.active ?? newestVersion(graph.versions)
}

export function newestVersion(versions: readonly Pick<VersionSummary, "version">[]): number | null {
  return versions.reduce<number | null>(
    (max, v) => (max === null || v.version > max ? v.version : max),
    null,
  )
}

/** A version in the picker: "Version 3 (live)", "Version 2 (retired)", "Version 1". */
export function workLabel(
  graph: Pick<GraphOverview, "active">,
  v: Pick<VersionSummary, "version" | "status">,
): string {
  if (v.version === graph.active) return `Version ${v.version} (live)`

  if (v.status === "RETIRED") return `Version ${v.version} (retired)`

  return `Version ${v.version}`
}
