/** The library's filter (search text, kind, unpublished changes) and per-graph facts. Pure. */

import { graphTitle } from "@/entities/flow"
import type { GraphKind, GraphOverview } from "@/shared/api/builder/dto"

export interface LibraryFilter {
  /** Matched against the name (and, for developers, the id), case-insensitive. */
  text: string
  kind: GraphKind | "ALL"
  draftOnly: boolean
}

export const NO_FILTER: LibraryFilter = { text: "", kind: "ALL", draftOnly: false }

/** The graphs `filter` lets through, sorted by title. */
export function filterGraphs(
  graphs: readonly GraphOverview[],
  filter: LibraryFilter,
): GraphOverview[] {
  const text = filter.text.trim().toLowerCase()

  return graphs
    .filter(
      (g) =>
        (filter.kind === "ALL" || g.kind === filter.kind) &&
        (!filter.draftOnly || g.draft_revision !== null) &&
        (!text ||
          graphTitle(g).toLowerCase().includes(text) ||
          g.graph_id.toLowerCase().includes(text)),
    )
    .toSorted((a, b) => graphTitle(a).localeCompare(graphTitle(b)))
}

/** The highest stored version, or null for a draft-only graph id. */
export function latestVersion(graph: Pick<GraphOverview, "versions">): number | null {
  return graph.versions.reduce<number | null>(
    (max, v) => (max === null || v.version > max ? v.version : max),
    null,
  )
}

/** The list's status, in words, with a tone for its pill: a root is live or not; a reusable part is ready or not. */
export function listStatus(graph: Pick<GraphOverview, "kind" | "active" | "versions">): {
  label: string
  tone: "on" | "off"
} {
  if (graph.kind === "SUBGRAPH") {
    const ready = graph.versions.flatMap((v) => (v.status === "PUBLISHED" ? [v.version] : []))

    return ready.length
      ? { label: `Ready to use · version ${Math.max(...ready)}`, tone: "on" }
      : { label: "Not ready yet", tone: "off" }
  }

  return graph.active !== null
    ? { label: `Live · version ${graph.active}`, tone: "on" }
    : { label: "Not live", tone: "off" }
}

/** The newest change: the draft's last save or the newest version, whichever is later, or null. */
export function lastChange(
  graph: Pick<GraphOverview, "versions">,
  draft?: { updated_at: string; updated_by: string } | null,
): { at: string; by: string } | null {
  const newest = graph.versions.reduce<(typeof graph.versions)[number] | null>(
    (best, v) => (best === null || v.published_at > best.published_at ? v : best),
    null,
  )
  const fromVersion = newest ? { at: newest.published_at, by: newest.published_by } : null

  if (draft && (!fromVersion || draft.updated_at > fromVersion.at))
    return { at: draft.updated_at, by: draft.updated_by }

  return fromVersion
}
