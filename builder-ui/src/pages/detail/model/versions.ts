/**
 * Where each version of a workflow sits (live, ready, previous, retired, available), which one
 * "Undo go-live" goes back to, and the words for a version's date and author. Pure.
 */

import { personName, shortDate } from "@/entities/flow"
import type { GraphEvent, GraphOverview } from "@/shared/api/builder/dto"
import { isBoolean, isNumber, isObject } from "@/shared/lib/guards"

/**
 * The version to go back to from the live one: the newest version made live before it that is
 * still published (from the history's activations, newest first), else the newest earlier
 * published version.
 */
export function undoTarget(
  graph: Pick<GraphOverview, "active" | "versions">,
  activations: readonly number[] = [],
): number | null {
  const active = graph.active

  if (active === null) return null

  const published = new Set(
    graph.versions.flatMap((v) => (v.status === "PUBLISHED" ? [v.version] : [])),
  )
  const before = activations.find((v) => v !== active && published.has(v))

  if (before !== undefined) return before

  const earlier = [...published].filter((v) => v < active)

  return earlier.length ? Math.max(...earlier) : null
}

/** Versions made live, newest first, from the history (`ACTIVATED`, and `PUBLISHED` with activation). */
export function activationsOf(events: readonly GraphEvent[]): number[] {
  return events.flatMap((e) => {
    if (e.version === null) return []

    const activated =
      e.kind === "ACTIVATED" || (e.kind === "PUBLISHED" && e.details.activated === true)

    return activated ? [e.version] : []
  })
}

interface BylineInput {
  at: string
  actor: string | null | undefined
}

/** "4 Oct, 21:22 by Asha" (no name for the local default or a machine). */
export function byline({ at, actor }: BylineInput): string {
  const who = personName(actor)

  return who ? `${shortDate(at)} by ${who}` : shortDate(at)
}

/** What the Publish tab hands over when it opens this page after a go-live. */
export interface JustPublished {
  version: number
  live: boolean
}

/** The router state the Publish tab navigates with, or null for any other visit. */
export function justPublishedOf(state: unknown): JustPublished | null {
  if (!isObject(state)) return null

  const just = state.justPublished

  if (!isObject(just) || !isNumber(just.version) || !isBoolean(just.live)) return null

  return { version: just.version, live: just.live }
}
