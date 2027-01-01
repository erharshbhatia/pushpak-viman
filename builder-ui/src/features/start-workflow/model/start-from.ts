/**
 * Start a new workflow from its name: blank,
 * from a graph template (`../config/templates.ts`), or as a copy of an existing graph
 * (`duplicate.ts`, wording kept, intents fresh). The graph id is generated from the name, unique
 * among the graphs and drafts the engine has right now (`entities/flow/model/ids.ts`), and never
 * shown. The draft is created (the server's skeleton) and the document saved over it, as an import
 * does; a copy also carries its layout and scenarios.
 */
import { useMutation, useQueryClient, type QueryClient } from "@tanstack/react-query"

import {
  withDerivedConnectors,
  graphIdFromName,
  newWorkflowIntentId,
  withNodeTitles,
  NO_VOCABULARY,
  type StoryVocabulary,
  vocabularyFrom,
} from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { DraftPage, DraftWithEtag, GraphKind, GraphVersion } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import {
  eventSourcesQuery,
  queryKeys,
  subgraphsQuery,
  toolsQuery,
} from "@/shared/api/builder/queries"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { templateById } from "../config/templates"
import { buildFromTemplate, type PublishedPart } from "./build-template"
import { duplicateDocument, duplicateScenarios, intentRenames, type CopyNaming } from "./duplicate"
import { blankDocument, type WorkflowAbout } from "./new-graph"

/** What a new workflow starts from: blank, a template, or a copy of another graph. */
export type StartSource =
  | { from: "blank" }
  | { from: "template"; templateId: string }
  | { from: "copy"; graphId: string; version: number | "draft" }

/** Everything the new-workflow page asks for: the name, the kind and the starting point. */
export interface StartRequest {
  /** What the author calls it; the graph id is generated from this. */
  about: WorkflowAbout
  kind: GraphKind
  source: StartSource
}

interface Contents {
  spec: JsonObject
  layout: JsonObject | null
  scenarios: JsonValue[]
}

/**
 * How many times a create is retried with the next free id when another author took it
 * meanwhile.
 */
const CREATE_ATTEMPTS = 3

/** Every graph id with a version or a draft, read now (not from a cache that may be stale). */
async function takenIds(api: BuilderApi): Promise<Set<string>> {
  const taken = new Set((await unwrap(api.listGraphs())).map((g) => g.graph_id))
  let cursor: string | null = null

  do {
    const page: DraftPage = await unwrap(api.listDrafts({ limit: 100, cursor }))

    for (const draft of page.items) taken.add(draft.graph_id)

    cursor = page.next_cursor
  } while (cursor)

  return taken
}

/**
 * Intent ids the live workflows use now (their active versions), so a new workflow's never
 * clashes at go-live. A version that cannot be read is skipped.
 */
async function takenIntents(api: BuilderApi): Promise<Set<string>> {
  const taken = new Set<string>()
  const graphs = await unwrap(api.listGraphs())
  const reads = graphs.flatMap((g) =>
    g.kind === "ROOT" && g.active !== null ? [api.getVersion(g.graph_id, g.active)] : [],
  )
  const versions = await Promise.all(reads)

  for (const version of versions) {
    if (!version.ok) continue

    const intents = version.data.spec.intents

    for (const intent of Array.isArray(intents) ? intents : []) {
      const id = asObject(intent).id

      if (typeof id === "string") taken.add(id)
    }
  }

  return taken
}

async function contentsOf({
  api,
  created,
  graphId,
  request: { about, kind, source },
}: {
  api: BuilderApi
  created: DraftWithEtag
  graphId: string
  request: StartRequest
}): Promise<Contents> {
  const taken = await takenIntents(api)
  const intentId = newWorkflowIntentId({ name: about.name, graphId, taken })

  if (source.from === "blank") {
    return {
      spec: blankDocument({ skeleton: created.draft.spec, about, intentId }),
      layout: null,
      scenarios: [],
    }
  }

  if (source.from === "template") {
    const template = templateById(source.templateId)

    if (!template) throw new Error(`no template ${source.templateId}`)

    // A template uses the server's published ready-made flows where it can.
    const parts = template.usesParts?.length ? await publishedParts(api) : []
    const spec = buildFromTemplate({ template, graphId, kind, about, intentId, parts })

    return { spec: await withConnectors(api, spec), layout: null, scenarios: [] }
  }

  const original = await originalOf(api, source)
  const naming: CopyNaming = {
    title: about.name,
    takenIntents: [...taken, ...originalIntents(original.spec)],
  }
  const description = about.description?.trim()

  if (description) naming.description = description

  const spec = duplicateDocument({
    document: original.spec,
    fromId: source.graphId,
    toId: graphId,
    naming,
  })

  return {
    spec,
    layout: original.layout,
    scenarios: duplicateScenarios({
      scenarios: original.scenarios,
      fromId: source.graphId,
      toId: graphId,
      intents: intentRenames({ original: original.spec, copy: spec }),
    }),
  }
}

/** The graph a copy is made from: its draft, or one of its stored versions. */
async function originalOf(
  api: BuilderApi,
  source: Extract<StartSource, { from: "copy" }>,
): Promise<Pick<GraphVersion, "spec" | "layout" | "scenarios">> {
  if (source.version === "draft") {
    const saved = await unwrap(api.getDraft(source.graphId))

    return saved.draft
  }

  return unwrap(api.getVersion(source.graphId, source.version))
}

/**
 * The catalog's words for naming nodes (tool, flow and event-source titles), from the editors'
 * cached catalog queries; plain words when the catalog cannot be read.
 */
export async function nodeVocabulary(
  api: BuilderApi,
  client: QueryClient,
): Promise<StoryVocabulary> {
  const forever = { staleTime: Infinity } as const

  try {
    const [tools, subgraphs, eventSources] = await Promise.all([
      client.fetchQuery({ ...toolsQuery(api), ...forever }),
      client.fetchQuery(subgraphsQuery(api)),
      client.fetchQuery(eventSourcesQuery(api)),
    ])

    return vocabularyFrom({ tools, subgraphs, eventSources })
  } catch {
    return NO_VOCABULARY
  }
}

/** The published ready-made flows, or none when the catalog cannot be read. */
async function publishedParts(api: BuilderApi): Promise<PublishedPart[]> {
  const result = await api.subgraphs()

  return result.ok ? result.data : []
}

/** `graph.connectors` worked out from the tools and types the document uses. */
async function withConnectors(api: BuilderApi, spec: JsonObject): Promise<JsonObject> {
  const [tools, types] = await Promise.all([api.tools(), api.types()])

  return tools.ok && types.ok
    ? withDerivedConnectors(spec, { tools: tools.data, types: types.data })
    : spec
}

function originalIntents(spec: JsonObject): string[] {
  const intents = Array.isArray(spec.intents) ? spec.intents : []

  return intents.flatMap((i) => {
    const id = asObject(i).id

    return typeof id === "string" ? [id] : []
  })
}

interface CreateUnderFreshIdInput {
  api: BuilderApi
  name: string
  kind: GraphKind
}

/** Create a draft under a fresh id from `name`, skipping ids taken meanwhile (409). */
async function createUnderFreshId({
  api,
  name,
  kind,
}: CreateUnderFreshIdInput): Promise<[string, DraftWithEtag]> {
  const taken = await takenIds(api)

  for (let attempt = 1; ; attempt++) {
    const graphId = graphIdFromName(name, taken)
    const created = await api.createDraft({ graphId, kind, fromVersion: null })

    if (created.ok) return [graphId, created.data]

    if (created.error.status !== 409 || attempt >= CREATE_ATTEMPTS) throw created.error

    taken.add(graphId)
  }
}

/**
 * Create a new workflow's draft; resolves with the saved draft (its `graph_id` is the generated
 * id).
 */
export function useStartFrom() {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: async (request: StartRequest) => {
      const [graphId, created] = await createUnderFreshId({
        api,
        name: request.about.name,
        kind: request.kind,
      })
      const contents = await contentsOf({ api, created, graphId, request })
      // A copy or a template arrives with every node named: the
      // author's titles are kept; the others get the unique names their cards would show.
      let spec = contents.spec

      if (request.source.from !== "blank") {
        const vocabulary = await nodeVocabulary(api, client)

        spec = withNodeTitles(contents.spec, vocabulary)
      }

      return unwrap(api.saveDraft({ graphId, etag: created.etag, body: { ...contents, spec } }))
    },
    onSuccess: (saved) => {
      client.setQueryData(queryKeys.draft(saved.draft.graph_id), saved)
      void client.invalidateQueries({ queryKey: queryKeys.graphs })
      void client.invalidateQueries({ queryKey: queryKeys.drafts })
    },
  })
}
