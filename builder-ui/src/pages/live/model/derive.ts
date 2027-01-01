/**
 * The Live page's model: which graph serves each intent on a channel, what the menu
 * offers, and which root graphs use each subgraph. Pure, over `/v1/builder` data only.
 *
 * It mirrors the backend's routing faithfully (engine/routing):
 * - **Catalog** (`ActiveCatalog._rebuild`): the active version of every ROOT graph, in graph-id
 *   order; each declares `intents`. A graph declaring an intent already taken (or one intent
 *   twice) is left out whole; every other graph is still offered. The engine first keeps the
 *   graphs its previous catalog offered, which only matters for a clash; activation refuses
 *   clashes, so a fresh start's order is what a reader can rely on.
 * - **Eligibility** (`is_eligible`): a graph with no `requires.channels` serves every channel;
 *   otherwise the channel must be listed (case-insensitive).
 * - **Menu** (`Router.menu`, `Replies.menu`): the eligible intents that declare a menu button,
 *   or every eligible intent when none does; each choice shows the intent's menu label
 *   (`menu_label`, in the catalog's language, en), else its graph's title.
 */

import { subgraphUses, storedMenuLabel, specHeader } from "@/entities/flow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** Specs by `graph@version`, as loaded so far. */
export type SpecsByRef = ReadonlyMap<string, JsonObject>

export const refOf = (graphId: string, version: number) => `${graphId}@${version}`

export interface IntentInfo {
  id: string
  description: string
  buttons: string[]
  /** Its stored `menu_label` in en, or `''`. */
  menuLabel: string
  /** Example utterances in the catalog's language (en). */
  examples: number
}

export type RootStatus = "offered" | "no-active-version" | "intent-clash" | "loading"

export interface RootRow {
  graphId: string
  title: string
  active: number | null
  /** The version whose intents are shown: the active one, else the latest. */
  shownVersion: number | null
  intents: IntentInfo[]
  /** `requires.channels`; empty means every channel. */
  channels: string[]
  status: RootStatus
  /** For `intent-clash`: the intents that clashed and the graphs that kept them. */
  clash: { intents: string[]; keptBy: string[] } | null
}

export interface IntentRoute {
  intent: string
  description: string
  graphId: string
  version: number
  title: string
  buttons: string[]
  /** What its menu choice shows: the menu label, else the graph's title. */
  label: string
  channels: string[]
  /** Eligible on the channel being looked at. */
  eligible: boolean
}

export interface MenuView {
  /** `buttons`: the intents that declare a menu button; `all`: none does, so every eligible one. */
  mode: "buttons" | "all" | "empty"
  entries: IntentRoute[]
}

export interface SubgraphUseRow {
  ref: string
  version: number
  /** The graph versions that pin it, and the node that does. */
  parents: { ref: string; nodeId: string }[]
  /** The active root versions that reach it, directly or through other subgraphs. */
  roots: string[]
}

export interface SubgraphRow {
  graphId: string
  title: string
  active: number | null
  uses: SubgraphUseRow[]
}

export interface LiveModel {
  roots: RootRow[]
  /** The catalog: one route per offered intent, catalog order. */
  routes: IntentRoute[]
  menu: MenuView
  subgraphs: SubgraphRow[]
  /**
   * Every active root's spec is loaded. Until then `routes` and `menu` are empty: a root still
   * loading may keep an intent a later one would otherwise seem to win.
   */
  complete: boolean
  /** Every channel some root graph names, for the channel picker. */
  channels: string[]
}

interface DeriveLiveInput {
  graphs: readonly GraphOverview[]
  specs: SpecsByRef
  channel: string
}

export function deriveLive({ graphs, specs, channel }: DeriveLiveInput): LiveModel {
  const roots = graphs
    .filter((g) => g.kind === "ROOT")
    .toSorted((a, b) => cmp(a.graph_id, b.graph_id))
  const taken = new Map<string, string>()
  const routes: IntentRoute[] = []
  const rows: RootRow[] = []

  for (const graph of roots) {
    const shownVersion = graph.active ?? latest(graph)
    const spec = shownVersion === null ? undefined : specs.get(refOf(graph.graph_id, shownVersion))
    const intents = spec ? intentsOf(spec) : []
    const channels = spec ? channelsOf(spec) : []
    const title = (spec && specHeader(spec).title) || graph.title
    const row: RootRow = {
      graphId: graph.graph_id,
      title,
      active: graph.active,
      shownVersion,
      intents,
      channels,
      status: rootStatus(graph.active, spec),
      clash: null,
    }

    rows.push(row)

    if (row.status !== "offered" || graph.active === null) continue

    const ids = intents.map((i) => i.id)
    const clashing = [
      ...new Set(ids.filter((id, i) => taken.has(id) || ids.indexOf(id) !== i)),
    ].toSorted()

    if (clashing.length > 0) {
      row.status = "intent-clash"
      row.clash = {
        intents: clashing,
        keptBy: [
          ...new Set(
            clashing.flatMap((id) =>
              taken.has(id) ? [defined(taken.get(id), "taken.get(id)")] : [],
            ),
          ),
        ].toSorted(),
      }
      continue
    }

    for (const intent of intents) {
      taken.set(intent.id, refOf(graph.graph_id, graph.active))
      routes.push({
        intent: intent.id,
        description: intent.description,
        graphId: graph.graph_id,
        version: graph.active,
        title,
        buttons: intent.buttons,
        label: intent.menuLabel || title,
        channels,
        eligible: isEligible(channels, channel),
      })
    }
  }

  const complete = rows.every((r) => r.status !== "loading")
  const offered = complete ? routes : []

  return {
    roots: rows,
    routes: offered,
    complete,
    menu: menuOf(offered),
    subgraphs: subgraphRows({ graphs, specs, roots: rows }),
    channels: [...new Set(rows.flatMap((r) => r.channels.map((c) => c.toUpperCase())))].toSorted(),
  }
}

/**
 * Every channel the root workflows' shown versions name, upper-cased and sorted: the same list
 * `deriveLive` gives as `channels`, without working out the routes for a channel.
 */
export function liveChannels(graphs: readonly GraphOverview[], specs: SpecsByRef): string[] {
  const channels = graphs.flatMap((graph) => {
    if (graph.kind !== "ROOT") return []

    const shownVersion = graph.active ?? latest(graph)
    const spec = shownVersion === null ? undefined : specs.get(refOf(graph.graph_id, shownVersion))

    return spec ? channelsOf(spec).map((c) => c.toUpperCase()) : []
  })

  return [...new Set(channels)].toSorted()
}

/** Whether a graph requiring `channels` serves `channel`: none listed serves every channel. */
export function isEligible(channels: readonly string[], channel: string): boolean {
  return channels.length === 0 || channels.some((c) => c.toUpperCase() === channel.toUpperCase())
}

/** The menu: the eligible routes that declare a menu button, else every eligible route. */
export function menuOf(routes: readonly IntentRoute[]): MenuView {
  const eligible = routes.filter((r) => r.eligible)
  const withButtons = eligible.filter((r) => r.buttons.length > 0)

  if (withButtons.length > 0) return { mode: "buttons", entries: withButtons }

  return eligible.length > 0 ? { mode: "all", entries: eligible } : { mode: "empty", entries: [] }
}

/**
 * Every `graph@version` whose spec the page needs: the shown version of each root graph, then
 * every subgraph version those pin, transitively (as far as `specs` has been loaded).
 */
export function specsToLoad(graphs: readonly GraphOverview[], specs: SpecsByRef): string[] {
  const want = new Set<string>()

  for (const g of graphs) {
    if (g.kind !== "ROOT") continue

    const v = g.active ?? latest(g)

    if (v !== null) want.add(refOf(g.graph_id, v))
  }

  const queue = [...want]

  while (queue.length > 0) {
    const spec = specs.get(defined(queue.pop(), "queue.pop()"))

    if (!spec) continue

    for (const use of subgraphUses(spec)) {
      if (!want.has(use.ref)) {
        want.add(use.ref)
        queue.push(use.ref)
      }
    }
  }

  return [...want].toSorted(cmp)
}

/** A root's status before clashes are checked: no live version, its spec still loading, or offered. */
function rootStatus(active: number | null, spec: JsonObject | undefined): RootStatus {
  if (active === null) return "no-active-version"

  return spec ? "offered" : "loading"
}

interface SubgraphRowsInput {
  graphs: readonly GraphOverview[]
  specs: SpecsByRef
  roots: readonly RootRow[]
}

function subgraphRows({ graphs, specs, roots }: SubgraphRowsInput): SubgraphRow[] {
  // Only what the engine offers: the offered roots and the versions they reach.
  const activeRoots = new Set(
    roots.flatMap((r) =>
      r.status === "offered" && r.active !== null ? [refOf(r.graphId, r.active)] : [],
    ),
  )
  const reachable = new Set<string>(activeRoots)
  const queue = [...activeRoots]

  while (queue.length > 0) {
    for (const use of subgraphUses(specs.get(defined(queue.pop(), "queue.pop()")) ?? {})) {
      if (!reachable.has(use.ref)) {
        reachable.add(use.ref)
        queue.push(use.ref)
      }
    }
  }

  const parents = new Map<string, { ref: string; nodeId: string }[]>()

  for (const ref of reachable) {
    for (const use of subgraphUses(specs.get(ref) ?? {})) {
      const list = parents.get(use.ref) ?? []

      list.push({ ref, nodeId: use.nodeId })
      parents.set(use.ref, list)
    }
  }

  const rootsReaching = (ref: string, seen = new Set<string>()): string[] => {
    if (seen.has(ref)) return []

    seen.add(ref)

    if (activeRoots.has(ref)) return [ref]

    return (parents.get(ref) ?? []).flatMap((p) => rootsReaching(p.ref, seen))
  }

  return graphs
    .filter((g) => g.kind === "SUBGRAPH")
    .toSorted((a, b) => cmp(a.graph_id, b.graph_id))
    .map((g) => ({
      graphId: g.graph_id,
      title: g.title,
      active: g.active,
      uses: g.versions.flatMap((v) => {
        const ref = refOf(g.graph_id, v.version)

        if (!parents.has(ref)) return []

        return [
          {
            ref,
            version: Number(ref.slice(ref.lastIndexOf("@") + 1)),
            parents: [...(parents.get(ref) ?? [])].toSorted((a, b) => cmp(a.ref, b.ref)),
            roots: [...new Set(rootsReaching(ref))].toSorted(cmp),
          },
        ]
      }),
    }))
}

function intentsOf(spec: JsonObject): IntentInfo[] {
  const raw = spec.intents

  if (!Array.isArray(raw)) return []

  return raw.flatMap((item) => {
    const intent = asObject(item)
    const id = stringAt(intent, "id")

    if (!id) return []

    const examples = asObject(intent.examples).en

    return [
      {
        id,
        description: stringAt(intent, "description") ?? "",
        buttons: strings(intent.buttons),
        menuLabel: storedMenuLabel(intent),
        examples: Array.isArray(examples) ? examples.length : 0,
      },
    ]
  })
}

function channelsOf(spec: JsonObject): string[] {
  return strings(asObject(spec.requires).channels)
}

function strings(value: JsonValue | undefined): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []
}

function stringAt(object: JsonObject, key: string): string | null {
  const value = object[key]

  return typeof value === "string" ? value : null
}

function latest(graph: GraphOverview): number | null {
  return graph.versions.reduce<number | null>(
    (max, v) => (max === null || v.version > max ? v.version : max),
    null,
  )
}

function cmp(a: string, b: string): number {
  if (a < b) return -1

  return a > b ? 1 : 0
}
