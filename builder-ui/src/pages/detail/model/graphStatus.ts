/** The detail page's status line for a workflow, in words. Pure. */
import type { GraphOverview } from "@/shared/api/builder/dto"

/** Whether customers can reach it now, in words. */
export function graphStatus(
  graph: Pick<GraphOverview, "kind" | "active" | "versions" | "draft_revision">,
): string {
  const published = graph.versions.some((v) => v.status === "PUBLISHED")
  const partReach = published ? "Published" : "Not published yet"
  const workflowReach = graph.active !== null ? "Live" : "Not live"
  const base = graph.kind === "SUBGRAPH" ? partReach : workflowReach

  return graph.draft_revision !== null ? `${base} · unpublished changes` : base
}

/** A badge in the page header: what it says and its tone. */
export interface StatusBadge {
  label: string
  tone: "success" | "brand" | "muted"
}

/**
 * The header's badges: whether customers can reach it ("Live: version 3", a reusable part's
 * "Published"), then "Unpublished changes" when a draft is in progress. Same facts as
 * `graphStatus`, split for badges.
 */
export function statusBadges(
  graph: Pick<GraphOverview, "kind" | "active" | "versions" | "draft_revision">,
): { reach: StatusBadge; changes: boolean } {
  const changes = graph.draft_revision !== null

  if (graph.kind === "SUBGRAPH") {
    const published = graph.versions.some((v) => v.status === "PUBLISHED")

    return {
      reach: published
        ? { label: "Published", tone: "brand" }
        : { label: "Not published yet", tone: "muted" },
      changes,
    }
  }

  return {
    reach:
      graph.active !== null
        ? { label: `Live: version ${graph.active}`, tone: "success" }
        : { label: "Not live", tone: "muted" },
    changes,
  }
}
