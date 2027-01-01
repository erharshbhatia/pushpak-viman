/**
 * Copy a graph as a new one. Only the places that
 * hold the graph id change, never wording:
 *
 * - the header: `graph.id` (and `version: 1`; the title becomes the copy's name when given);
 * - quoted id prefixes inside node and policy expressions, such as a counter namespace
 *   `'<id>.failures'`, so the copy keeps its own counts apart from the original;
 * - in scenarios, a value that names the graph exactly (`target`, `graph`, `root`, as
 *   `<id>` or `<id>@<version>`).
 *
 * Titles, descriptions, responses, queue names and every other text stay as they are, even
 * when the id is an ordinary word ("emergency"). The copy's intents get fresh ids and names
 * from the copy's name, so two live graphs never claim the same intent (B002), and no menu
 * button (the original keeps its menu entry); they keep the original's phrases, which are what
 * customers really say. Node ids, slots and layout are kept. Pure.
 */
import { intentIdFromName, specHeader } from "@/entities/flow"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** How a copy is named: its title, its description and the intent ids it must avoid. */
export interface CopyNaming {
  /**
   * The copy's name (its title); its intents are named from it. Defaults to the original title.
   */
  title?: string
  /** The copy's description; the original's when not given. */
  description?: string | null
  /** Intent ids other workflows already use, so the copy's never clash at go-live. */
  takenIntents?: Iterable<string>
}

function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
}

function mapStrings(value: JsonValue, map: (text: string) => string): JsonValue {
  if (typeof value === "string") return map(value)

  if (Array.isArray(value)) return value.map((v) => mapStrings(v, map))

  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, mapStrings(v, map)]))
  }

  return value
}

interface QuotedPrefixInput {
  from: string
  to: string
}

/** `'<from>.` / `"<from>.` (a quoted id prefix in an expression) → the same with `to`. */
function quotedPrefix({ from, to }: QuotedPrefixInput): (text: string) => string {
  const pattern = new RegExp(`(['"])${escape(from)}\\.`, "g")

  return (text) => text.replace(pattern, `$1${to}.`)
}

interface FreshIntentsInput {
  intents: JsonValue | undefined
  name: string
  elsewhere?: Iterable<string>
}

/**
 * Fresh intents for the copy: one per original, named from `name`, unique within the copy and
 * among `elsewhere` (intent ids other workflows already use); each keeps the original's phrases.
 */
export function freshIntents({ intents, name, elsewhere = [] }: FreshIntentsInput): JsonValue[] {
  if (!Array.isArray(intents)) return []

  const taken = new Set<string>(elsewhere)

  return intents.map((raw, index) => {
    const id = intentIdFromName(name, taken)

    taken.add(id)
    const description = index === 0 ? name : `${name} (${index + 1})`
    const examples = asObject(asObject(raw).examples)

    return { id, description, examples: structuredClone(examples), buttons: [] }
  })
}

interface DuplicateDocumentInput {
  document: JsonObject
  fromId: string
  toId: string
  naming?: CopyNaming
}

/** The graph document as a copy under `toId`: the header, quoted id prefixes and fresh intents. */
export function duplicateDocument({
  document,
  fromId,
  toId,
  naming = {},
}: DuplicateDocumentInput): JsonObject {
  const header = specHeader(document)
  const title = naming.title?.trim() || (header.title ?? toId)
  const prefix = quotedPrefix({ from: fromId, to: toId })
  const copy: JsonObject = { ...document }

  for (const section of ["nodes", "policies"] as const) {
    if (document[section] !== undefined) copy[section] = mapStrings(document[section], prefix)
  }

  if (document.intents !== undefined && document.intents !== null) {
    copy.intents = freshIntents({
      intents: document.intents,
      name: title,
      elsewhere: naming.takenIntents,
    })
  }

  const graph: JsonObject = { ...header.stored, id: toId, version: 1, title }

  if (naming.description !== undefined) graph.description = naming.description

  return { ...copy, graph }
}

/** Keys of a scenario whose value names a graph (the root under test, a binding target). */
const GRAPH_KEYS = new Set(["target", "graph", "root"])

/** The `id` of each of the document's intents, in order (whatever value it holds). */
const intentIds = (doc: JsonObject) =>
  (Array.isArray(doc.intents) ? doc.intents : []).map((intent) => asObject(intent).id)

interface IntentRenamesInput {
  original: JsonObject
  copy: JsonObject
}

/** Old intent id → the copy's, by position (`duplicateDocument` keeps the intents' order). */
export function intentRenames({ original, copy }: IntentRenamesInput): Map<string, string> {
  const before = intentIds(original)
  const after = intentIds(copy)
  const out = new Map<string, string>()

  before.forEach((id, i) => {
    const next = after[i]

    if (typeof id === "string" && typeof next === "string" && id !== next) out.set(id, next)
  })

  return out
}

interface RetargetScenarioInput {
  value: JsonValue
  fromId: string
  toId: string
  intents: ReadonlyMap<string, string>
}

function retargetScenario({ value, fromId, toId, intents }: RetargetScenarioInput): JsonValue {
  if (typeof value === "string") return intents.get(value) ?? value

  if (Array.isArray(value))
    return value.map((v) => retargetScenario({ value: v, fromId, toId, intents }))

  if (value === null || typeof value !== "object") return value

  return Object.fromEntries(
    Object.entries(value).map(([key, v]) => {
      if (GRAPH_KEYS.has(key) && typeof v === "string") {
        if (v === fromId) return [key, toId]

        if (v.startsWith(`${fromId}@`)) return [key, `${toId}@${v.slice(fromId.length + 1)}`]
      }

      return [key, retargetScenario({ value: v, fromId, toId, intents })]
    }),
  )
}

interface DuplicateScenariosInput {
  scenarios: readonly JsonValue[]
  fromId: string
  toId: string
  intents?: ReadonlyMap<string, string>
}

/**
 * Scenarios travel with the copy: only values naming the graph (or, exactly, one of its renamed
 * intent ids) change, never their wording.
 */
export function duplicateScenarios({
  scenarios,
  fromId,
  toId,
  intents = new Map(),
}: DuplicateScenariosInput): JsonValue[] {
  return scenarios.map((s) => retargetScenario({ value: s, fromId, toId, intents }))
}
