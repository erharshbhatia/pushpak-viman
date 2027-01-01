/**
 * What the scenario forms pick from, read from the server and the draft:
 * - the draft's frame tree (its nodes and those of the subgraph versions it pins, loaded with
 *   `getVersion` until no pin is missing), and the trees of the active root graphs, which is
 *   where a subgraph's scenarios run (`restart_instance → collect_feedback/ask_rating`), with the
 *   draft's working copy standing in for its own pinned version;
 * - the preview options (`GET /previews/options`): fixtures, their customers, event
 *   sources and statuses. Without `RE_BUILDER__PREVIEW_WORLDS` they are not configured and the
 *   forms fall back to free text.
 */
import { useQueries, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query"
import { createContext, useContext, useMemo } from "react"

import {
  graphTitleFor as graphTitle,
  labelOf,
  nodeName,
  outcomeLabel,
  callbacksOf,
  specNodes,
} from "@/entities/flow"
import { isRelevant, withStoredFixtures, workflowCoverage, fixtureBase } from "@/entities/scenario"
import type { EntryDefaults } from "@/entities/scenario"
import { eventKeyFor } from "@/features/test-from-chat"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphVersion, PreviewOptions, ToolOut } from "@/shared/api/builder/dto"
import { previewOptionsQuery } from "@/shared/api/builder/preview-queries"
import {
  queryKeys,
  toolsQuery,
  useFixtures,
  useGraphs,
  versionQuery,
} from "@/shared/api/builder/queries"
import { defined } from "@/shared/lib/defined"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"

import {
  contextSlots,
  edgeLabels,
  scenarioIndexes,
  intentButtons,
  missingPins,
  outcomesOf,
  parsePin,
  pinKey,
  policyRules,
  toolOperations,
  type ButtonOption,
  type FrameNode,
  type Pin,
  type SpecLookup,
} from "./positions"
import type { Choice } from "./words"

/** Everything the scenario forms pick from, read from the server and the draft. */
export interface ScenarioWorld {
  graphId: string
  kind: "ROOT" | "SUBGRAPH"
  /** Lookup order for a cursor: the draft's tree, then the root trees that enter it, then the rest. */
  indexes: FrameNode[][]
  /** The frame paths the cursor and node pickers list. */
  paths: string[]
  /** The same paths by name: "Is this your account? (inside Identify account)". */
  pathChoices: Choice[]
  /** Only the cards a conversation can stop at (questions, waits, hand-overs), by name. */
  waitChoices: Choice[]
  /** The graph's endings by name (`TICKET_OPENED` shown as "Ticket opened"). */
  outcomeChoices: Choice[]
  /** What a new script entry starts from (the system the graph waits on, the record it follows). */
  entryDefaults: EntryDefaults
  /** A system's name (the catalog label, else the name in words) and a status's label. */
  sourceLabel: (source: string) => string
  statusChoices: (source: string) => Choice[]
  menu: ButtonOption[]
  slots: Map<string, string>
  tools: string[]
  policies: Map<string, string[]>
  outcomes: string[]
  edges: string[]
  /** Root graph ids (for `expect.root` and `assert.outcomes`). */
  roots: string[]
  channels: string[]
  /** The systems this workflow hears from (its waits, its actions' status updates). */
  eventSources: string[]
  /** The test data made for this workflow (ids), best first; every one when none says. */
  fixtures: string[]
  storedFixtures?: string[]
  /** Preview options when configured on engine-api, else null (free text). */
  options: PreviewOptions | null
  /** Versions still loading (the pickers grow when they arrive). */
  loading: boolean
}

/** Keep a scenario's stored base selectable even when the server's list is still loading. */
export function scenarioFixtures(
  world: Pick<ScenarioWorld, "fixtures">,
  scenario: JsonValue,
): string[] {
  const base = fixtureBase(asObject(scenario).fixture)

  return [...new Set([...world.fixtures, ...(base ? [base] : [])])]
}

/** The preview options (fixtures, customers, event sources); the query fails when they are not configured. */
export function usePreviewOptions() {
  const api = useApi()

  return useQuery({ ...previewOptionsQuery(api), staleTime: 5 * 60_000, retry: false })
}

interface UseScenarioWorldInput {
  graphId: string
  kind: "ROOT" | "SUBGRAPH"
  spec: JsonObject
}

/** The scenario world of a draft, filled in as its versions load. */
export function useScenarioWorld({ graphId, kind, spec }: UseScenarioWorldInput): ScenarioWorld {
  const api = useApi()
  const client = useQueryClient()
  const graphs = useGraphs()
  const options = usePreviewOptions()
  const stored = useFixtures()
  const mergedOptions = useMemo(
    () => (options.data ? withStoredFixtures(options.data, stored.data ?? []) : null),
    [options.data, stored.data],
  )
  const tools = useQuery({ ...toolsQuery(api), staleTime: Infinity })
  const rootPins = useMemo(
    () =>
      (graphs.data ?? []).flatMap((g) =>
        g.kind === "ROOT" && g.active !== null && g.graph_id !== graphId
          ? [`${g.graph_id}@${g.active}`]
          : [],
      ),
    [graphs.data, graphId],
  )

  // The draft's working copy stands in for its own pinned version; other pins read the cache.
  // Each loaded version reveals the pins below it, so the wanted list grows until nothing is
  // missing (useQueries re-renders on every result).
  const inCache = new Set<string>()
  const lookup: SpecLookup = (pin) => {
    if (pin.graphId === graphId) return spec

    const sub = cachedSpec(client, pin)

    if (sub) inCache.add(pinKey(pin))

    return sub
  }
  const wanted = new Set<string>(rootPins)

  for (const pin of missingPins(spec, lookup)) wanted.add(pin)

  for (const key of rootPins) {
    const root = lookup(defined(parsePin(key), "parsePin(key)"))

    if (root) for (const pin of missingPins(root, lookup)) wanted.add(pin)
  }

  const results = useQueries({
    queries: [...wanted].toSorted().map((key) => {
      const pin = defined(parsePin(key), "parsePin(key)")

      const { queryKey, queryFn } = versionQuery({
        api,
        graphId: pin.graphId,
        version: pin.version,
      })

      return { queryKey, queryFn, staleTime: Infinity } // published versions are immutable
    }),
  })
  // Published versions never change, so the set of versions found in the cache stands for every
  // spec read above: the world below is derived again only when one arrives or goes.
  const foundKey = [...inCache].toSorted().join(",")
  const cached = useMemo(() => cachedSpecs(client, foundKey), [client, foundKey])
  const loading = graphs.isPending || results.some((r) => r.isPending)

  return useMemo((): ScenarioWorld => {
    // A pin past the depth guard was not walked above: it reads the cache as before.
    const read: SpecLookup = (pin) =>
      pin.graphId === graphId ? spec : (cached.get(pinKey(pin)) ?? cachedSpec(client, pin))
    const roots = rootPins.flatMap((key) => {
      const root = read(defined(parsePin(key), "parsePin(key)"))

      return root ? [root] : []
    })
    const { own, hosts, indexes } = scenarioIndexes({ spec, roots, lookup: read })
    const visible = kind === "SUBGRAPH" && hosts.length > 0 ? hosts : [own]
    const paths = [...new Set(visible.flat().map((n) => n.path))].toSorted(byDepthThenName)
    const byPath = new Map(visible.flat().map((n) => [n.path, n]))
    const titles = graphs.data ?? []
    const pathChoices: Choice[] = paths.map((path) => {
      const found = byPath.get(path)
      const name = nodeName(path, found?.node)
      const inside =
        path.includes("/") && found ? ` (inside ${graphTitle(titles, found.graphId)})` : ""

      return { value: path, label: `${name}${inside}` }
    })
    const waitChoices = pathChoices.filter((c) => {
      const type = asObject(byPath.get(c.value)?.node).type

      return typeof type === "string" && WAITING_TYPES.has(type)
    })
    const allNodes = indexes.flat()
    const ownNodes = visible.flat()
    const eventSource =
      specNodes(spec).find(({ type, source }) => type === "WAIT_EVENT" && source !== null)
        ?.source ?? null
    const sources = options.data?.configured ? options.data.event_sources : []
    // A source's plain `title` and its `status_labels{value: label}`.
    const sourceLabel = (source: string) =>
      sources.find((s) => s.name === source)?.title?.trim() || labelOf(source)
    const statusChoices = (source: string): Choice[] => {
      const found = sources.find((s) => s.name === source)

      return (found?.statuses ?? []).map((value) => ({
        value,
        label: found?.status_labels?.[value]?.trim() || labelOf(value),
      }))
    }
    const specsInScope = [spec, ...specsOf(allNodes, read)]

    const requires = asObject(spec.requires).channels
    const declared = Array.isArray(requires)
      ? requires.filter((c): c is string => typeof c === "string")
      : []
    const offered = options.data?.configured
      ? options.data.channels.map((c) => c.toUpperCase())
      : []

    return {
      graphId,
      kind,
      indexes,
      paths,
      pathChoices,
      waitChoices,
      outcomeChoices: outcomesOf(spec).map((code) => ({ value: code, label: outcomeLabel(code) })),
      entryDefaults: {
        eventSource: eventSource ?? sources[0]?.name ?? null,
        eventKey: eventSource
          ? eventKeyFor({ spec, source: eventSource, tools: tools.data ?? [] })
          : null,
      },
      sourceLabel,
      statusChoices,
      menu: intentButtons(spec),
      slots: contextSlots(specsInScope),
      // Only the tools this graph (and the subgraphs it uses) calls: never another workflow's.
      tools: toolOperations(ownNodes.length ? ownNodes : allNodes),
      policies: policyRules(specsInScope),
      outcomes: outcomesOf(spec),
      edges: edgeLabels(allNodes),
      roots: [
        ...new Set([
          ...(kind === "ROOT" ? [graphId] : []),
          ...rootPins.map((k) => defined(parsePin(k), "parsePin(k)").graphId),
        ]),
      ].toSorted(),
      channels: [...new Set(["CLI", ...declared, ...(declared.length ? [] : offered)])],
      eventSources: heardFrom(spec, tools.data ?? []),
      fixtures: [
        ...new Set([
          ...madeFor(mergedOptions?.fixtures ?? [], spec),
          ...(stored.data ?? []).map((fixture) => fixture.id),
        ]),
      ],
      options: mergedOptions,
      storedFixtures: (stored.data ?? []).map((fixture) => fixture.id),
      loading,
    }
  }, [
    graphId,
    kind,
    spec,
    client,
    cached,
    rootPins,
    graphs.data,
    options.data,
    stored.data,
    tools.data,
    mergedOptions,
    loading,
  ])
}

/** A published version's spec as the query cache holds it, or undefined while it is not loaded. */
function cachedSpec(client: QueryClient, pin: Pin): JsonObject | undefined {
  return client.getQueryData<GraphVersion>(queryKeys.version(pin.graphId, pin.version))?.spec
}

/** The cached specs of the pins in `keys` (comma-separated pin keys), by pin key. */
function cachedSpecs(client: QueryClient, keys: string): Map<string, JsonObject> {
  const out = new Map<string, JsonObject>()

  for (const key of keys ? keys.split(",") : []) {
    const pin = parsePin(key)
    const sub = pin ? cachedSpec(client, pin) : undefined

    if (sub) out.set(key, sub)
  }

  return out
}

/** Event sources the workflow waits on or links by hand, and those its actions' updates come from. */
export function heardFrom(spec: JsonObject, tools: readonly ToolOut[]): string[] {
  const out = new Set<string>()

  for (const node of specNodes(spec)) {
    if (node.type === "WAIT_EVENT" && node.source !== null) out.add(node.source)

    const linked = asObject(node.stored.correlate).source

    if (typeof linked === "string" && linked) out.add(linked)

    if (node.type === "ACT")
      for (const c of callbacksOf(tools.find((t) => t.name === node.tool))) out.add(c.source)
  }

  return [...out]
}

/**
 * The test data made for this workflow: fixtures whose `covers` name something it uses, else
 * those that do not say what they cover, else all.
 */
export function madeFor(
  fixtures: readonly PreviewOptions["fixtures"][number][],
  spec: JsonObject,
): string[] {
  const coverage = workflowCoverage(spec)
  const relevant = fixtures.flatMap((f) => (isRelevant(f, coverage) === true ? [f.id] : []))

  if (relevant.length) return relevant

  const unknown = fixtures.flatMap((f) => (isRelevant(f, coverage) === null ? [f.id] : []))

  if (unknown.length) return unknown

  return fixtures.map((f) => f.id)
}

/** The specs of the subgraphs entered in `nodes` (each pinned version once). */
function specsOf(nodes: readonly FrameNode[], lookup: SpecLookup): JsonObject[] {
  const out = new Map<string, JsonObject>()

  for (const { node } of nodes) {
    const pin = node.type === "SUBGRAPH" ? parsePin(node.graph) : null
    const sub = pin ? lookup(pin) : undefined

    if (pin && sub) out.set(pinKey(pin), sub)
  }

  return [...out.values()]
}

/** Root nodes first, then one frame down, and so on; by name within a level. */
function byDepthThenName(a: string, b: string): number {
  return depth(a) - depth(b) || a.localeCompare(b)
}

/** How many frames down a path is (`node` 1, `sub/node` 2). */
function depth(path: string): number {
  return path.split("/").length
}

const WorldContext = createContext<ScenarioWorld | null>(null)

/** Gives the forms below it the scenario world. */
export const ScenarioWorldProvider = WorldContext.Provider

/** Node types a conversation stops at: where "Bot should be at" can point. */
const WAITING_TYPES = new Set([
  "COLLECT",
  "CONFIRM",
  "CHOOSE",
  "WAIT_EVENT",
  "WAIT_TIMER",
  "HANDOFF",
])

/** The world of the scenario being edited; an empty one outside a provider (unit renders). */
export function useWorld(): ScenarioWorld {
  return useContext(WorldContext) ?? EMPTY_WORLD
}

/** A world with nothing to pick from: the forms fall back to free text. */
export const EMPTY_WORLD: ScenarioWorld = {
  graphId: "",
  kind: "ROOT",
  indexes: [],
  paths: [],
  pathChoices: [],
  waitChoices: [],
  outcomeChoices: [],
  entryDefaults: {},
  sourceLabel: (source) => labelOf(source),
  statusChoices: () => [],
  menu: [],
  slots: new Map(),
  tools: [],
  policies: new Map(),
  outcomes: [],
  edges: [],
  roots: [],
  channels: ["CLI"],
  eventSources: [],
  fixtures: [],
  options: null,
  loading: false,
}
