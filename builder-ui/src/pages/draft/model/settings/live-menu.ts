/**
 * The main-menu entries live workflows use now: the picker under "Show on
 * the main menu as" lists them, so an author can reuse an entry's wording and sees what is
 * already on the menu; a label another live workflow uses is flagged. Read from each live
 * workflow's active version: its spec holds the buttons and the labels (`intents[].menu_label`).
 */
import { useQueries, type UseQueryResult } from "@tanstack/react-query"
import { useMemo } from "react"

import { labelOfButton, storedMenuLabel, specHeader } from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphVersion } from "@/shared/api/builder/dto"
import { useGraphs, versionQuery } from "@/shared/api/builder/queries"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** One main-menu entry a live workflow shows. */
export interface MenuEntry {
  buttonId: string
  /** The label as its author typed it (`menu_label.en`), else the button read as words. */
  label: string
  graphId: string
  /** The workflow's name. */
  workflow: string
}

/** A live workflow's active version, as the menu reads it. */
export interface LiveVersion {
  graphId: string
  title: string
  spec: JsonObject
}

/** One entry per menu button of each live version, in workflow order. Pure. */
export function liveMenuEntries(versions: readonly LiveVersion[]): MenuEntry[] {
  const out: MenuEntry[] = []

  for (const version of versions) {
    const intents = Array.isArray(version.spec.intents) ? version.spec.intents : []

    for (const raw of intents) {
      const intent = asObject(raw)
      const buttons = intent.buttons

      for (const buttonId of Array.isArray(buttons) ? buttons : []) {
        if (
          typeof buttonId !== "string" ||
          out.some((e) => e.buttonId === buttonId && e.graphId === version.graphId)
        )
          continue

        out.push({
          buttonId,
          label: storedMenuLabel(intent) || labelOfButton(buttonId),
          graphId: version.graphId,
          workflow: version.title,
        })
      }
    }
  }

  return out
}

const SPACES = /\s+/g

/** A label as labels are compared: trimmed, spacing collapsed, lower case. */
function comparable(label: string): string {
  return label.trim().replace(SPACES, " ").toLowerCase()
}

interface EntryUsingInput {
  label: string
  entries: readonly MenuEntry[]
  graphId: string
  buttonId?: string
}

/**
 * Another workflow's entry with the same label (compared without case and spacing) under a
 * different button, if any: two look-alike entries. Sharing an entry picked from the list (the
 * same button) is not a clash.
 */
export function entryUsing({
  label,
  entries,
  graphId,
  buttonId = "",
}: EntryUsingInput): MenuEntry | undefined {
  const key = comparable(label)

  if (!key) return undefined

  return entries.find(
    (e) => e.graphId !== graphId && e.buttonId !== buttonId && comparable(e.label) === key,
  )
}

/** The live menu entries, loading each live workflow's active version (immutable, cached forever). */
export function useLiveMenu(): { entries: MenuEntry[]; pending: boolean } {
  const api = useApi()
  const graphs = useGraphs()
  const live = (graphs.data ?? []).flatMap((g) =>
    g.kind === "ROOT" && g.active !== null ? [{ graphId: g.graph_id, active: g.active }] : [],
  )
  const { versions, pending } = useQueries({
    queries: live.map(({ graphId, active }) => {
      const { queryKey, queryFn } = versionQuery({ api, graphId, version: active })

      return { queryKey, queryFn, staleTime: Infinity }
    }),
    combine: loadedVersions,
  })
  const entries = useMemo(
    () =>
      liveMenuEntries(
        versions.map((d) => {
          const title = specHeader(d.spec).title

          return {
            graphId: d.graph_id,
            title: title ?? d.graph_id,
            spec: d.spec,
          }
        }),
      ),
    [versions],
  )

  return { entries, pending: graphs.isPending || pending }
}

/**
 * The versions loaded so far. The query client shares the combined value structurally, so
 * `versions` keeps its identity until another version loads.
 */
function loadedVersions(results: UseQueryResult<GraphVersion>[]): {
  versions: GraphVersion[]
  pending: boolean
} {
  return {
    versions: results.flatMap((r) => (r.data ? [r.data] : [])),
    pending: results.some((r) => r.isPending),
  }
}
