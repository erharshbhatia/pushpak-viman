/**
 * How a new graph starts. The server's skeleton for a new graph id validates, but its
 * placeholder nodes (`reply`, `done`) cannot be renamed once saved, so authors deleted and rebuilt
 * them. The new-graph form can instead start from one node the author
 * names and picks the type of: the skeleton's nodes and the placeholder response go, and the
 * chosen node becomes the entry. Pure: no React.
 */
import {
  intentIdFromName,
  nodeIds,
  specDefaults,
  specHeader,
  specNodes,
  specResponses,
} from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

/** How a new graph starts: the server's skeleton, or one node the author names and types. */
export type NewGraphStart = { kind: "skeleton" } | { kind: "node"; nodeId: string; type: string }

/** What the author says about a new workflow: its name and, optionally, what it does. */
export interface WorkflowAbout {
  name: string
  description?: string
  /** What customers say to start it (root workflows), one phrase each; none is fine. */
  phrases?: readonly string[]
}

/** The phrases the author typed, one per line, trimmed, blanks and repeats dropped. */
export function phrasesFrom(text: string): string[] {
  return [
    ...new Set(
      text.split("\n").flatMap((line) => {
        const phrase = line.trim()

        return phrase ? [phrase] : []
      }),
    ),
  ]
}

interface HeaderForInput {
  graphId: string
  kind: string
  about: WorkflowAbout
}

/** The header of a new workflow: the name is the title; the id is the generated one. */
export function headerFor({ graphId, kind, about }: HeaderForInput): JsonObject {
  const header: JsonObject = { id: graphId, version: 1, kind, title: about.name.trim() }
  const description = about.description?.trim()

  if (description) header.description = description

  return header
}

/**
 * One way to start, named after the workflow, with the phrases the author gave on the New page
 * and no others: the workflow's own name is not something customers
 * say, so it never trains routing. With none, the
 * "Check before going live" list and the validator (V013) ask the author for real phrases.
 * `intentId` is the id made unique among the workflows the engine has (`start-from.ts`).
 */
export function firstIntent(about: WorkflowAbout, intentId?: string): JsonObject {
  const name = about.name.trim()
  const examples = [...(about.phrases ?? [])]

  return {
    id: intentId ?? intentIdFromName(name, []),
    description: name,
    examples: { en: examples },
    buttons: [],
  }
}

interface BlankDocumentInput {
  skeleton: JsonObject
  about: WorkflowAbout
  intentId?: string
}

/**
 * A blank workflow: the server's skeleton with no nodes and no
 * entry, so the canvas opens empty and the first node placed becomes the start (nothing is
 * red before the author has done anything). The name is the title; a root graph gets one way to
 * start named after it (no phrases yet) and the 24-hour reply wait; a
 * reusable part gets an empty interface.
 */
export function blankDocument({ skeleton, about, intentId }: BlankDocumentInput): JsonObject {
  const header = specHeader(skeleton)
  const kind = header.kind ?? "ROOT"
  const graphId = header.id ?? ""
  const graph = { ...header.stored, ...headerFor({ graphId, kind, about }) }

  if (kind === "SUBGRAPH") {
    return { graph, interface: { inputs: {}, outputs: {}, outcomes: [] }, nodes: {} }
  }

  return {
    graph,
    intents: [firstIntent(about, intentId)],
    defaults: { prompt_ttl: "24h" },
    nodes: {},
  }
}

/**
 * A node id: lowercase letters, digits and `_`, starting with a letter (as the node editor
 * checks).
 */
export function isNodeId(value: string): boolean {
  return /^[a-z][a-z0-9_]*$/.test(value)
}

interface StartFromNodeInput {
  skeleton: JsonObject
  nodeId: string
  type: string
}

/**
 * The skeleton with its nodes replaced by one node `{type}` named `nodeId`, which is the entry.
 * Responses and `defaults.on_prompt_expired` that only the removed nodes used go too; every
 * other key (header, intents, interface, ...) is kept.
 */
export function startFromNode({ skeleton, nodeId, type }: StartFromNodeInput): JsonObject {
  const removed = new Set(nodeIds(skeleton))

  removed.delete(nodeId)
  const placeholders = new Set(
    specNodes(skeleton).flatMap(({ stored }) =>
      typeof stored.message === "string" ? [stored.message] : [],
    ),
  )
  const next: JsonObject = { ...skeleton, entry: nodeId, nodes: { [nodeId]: { type } } }

  if (skeleton.responses !== undefined) {
    const responses = Object.fromEntries(
      Object.entries(specResponses(skeleton)).filter(([name]) => !placeholders.has(name)),
    )

    if (Object.keys(responses).length > 0) next.responses = responses
    else delete next.responses
  }

  if (skeleton.defaults !== undefined && skeleton.defaults !== null) {
    const defaults = specDefaults(skeleton)
    const expired = defaults.on_prompt_expired

    if (typeof expired === "string" && removed.has(expired)) {
      const { on_prompt_expired: _dropped, ...rest } = defaults

      next.defaults = rest
    }
  }

  return next
}
