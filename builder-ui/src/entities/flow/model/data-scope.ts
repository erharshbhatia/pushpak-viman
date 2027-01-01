/**
 * What an expression in this graph may read (graph-format §5.1), for the data picker and CEL
 * suggestions: the declared `ctx` slots (and the fields of their named types, from the catalog
 * and the graph's own `types`), `params`, subgraph `input`, the built-in names, and the
 * node-local names a field allows (`value`, `item`, `result`). Also the ids a node can refer to:
 * responses, prompts, policies, local types, interface outcomes and outputs. Everything comes
 * from the document and the catalog; nothing here knows a tenant or a workflow.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { specContext, specParams, specPrompts, specResponse, specResponses } from "./spec"

/** One thing an expression can read at a node: its path, type and origin. */
export interface ScopeEntry {
  /** `ctx.account`, `ctx.account.id`, `params.max_attempts`, `turn.text`, ... */
  path: string
  /** Declared type, when known (`acme.Account`, `int`, `list<local.Foo>`). */
  type: string | null
  /** Where it comes from, for the picker (`context`, `params`, `input`, `built-in`, `local`). */
  origin: "context" | "params" | "input" | "built-in" | "local"
  /** The field in words ("ECC case › Stage"), when the editor added them (`scope-words.ts`). */
  label?: string
  /** The saved item it belongs to, for grouping pickers ("ECC case", "From the conversation"). */
  group?: string
  /** Plain labels of its values (an enum's codes → the catalog's words). */
  valueLabels?: Readonly<Record<string, string>>
  /** A list's item fields, from the catalog's named type (`scope-words.ts`). */
  itemFields?: readonly ScopeItemField[]
  /** Whether it is saved before the node being edited (`slot-flow.ts`); absent: not known. */
  availability?: "always" | "sometimes" | "never"
}

/** One field of a list's items: its name, type and words. */
export interface ScopeItemField {
  name: string
  type: string
  label: string
  valueLabels?: Readonly<Record<string, string>>
}

/** A named type and its fields, for walking into a slot of that type. */
export interface NamedTypeFields {
  name: string
  fields: readonly { name: string; type: string }[]
}

/** Engine built-ins every expression may read (graph-format §5.1). */
const BUILT_INS: readonly ScopeEntry[] = [
  { path: "turn.text", type: "string", origin: "built-in" },
  { path: "turn.button", type: "string", origin: "built-in" },
  { path: "turn.attachments", type: "list", origin: "built-in" },
  { path: "conversation.id", type: "string", origin: "built-in" },
  { path: "conversation.channel", type: "string", origin: "built-in" },
  { path: "conversation.language", type: "string", origin: "built-in" },
  { path: "conversation.contact.id", type: "string", origin: "built-in" },
  { path: "conversation.contact.mobile", type: "string", origin: "built-in" },
  { path: "traversal.id", type: "string", origin: "built-in" },
  { path: "now", type: "datetime", origin: "built-in" },
]

/** What each node-local name is (graph-format §5.1). */
export const LOCAL_NAMES = {
  value: "the candidate slot value (COLLECT validators)",
  item: "the element (per-item mappings)",
  result: "this node's own output (edge guards)",
} satisfies Record<string, string>

const MAX_DEPTH = 3

interface DataScopeInput {
  spec: JsonObject
  namedTypes: readonly NamedTypeFields[]
  locals?: readonly string[]
}

/** Everything an expression can read in `spec`: slots, their fields, params, inputs and built-ins. */
export function dataScope({ spec, namedTypes, locals = [] }: DataScopeInput): ScopeEntry[] {
  const types = typeIndex(spec, namedTypes)
  const out: ScopeEntry[] = []

  for (const [slot, raw] of Object.entries(specContext(spec))) {
    const type = typeName(asObject(raw).type)

    expand({ path: `ctx.${slot}`, type, origin: "context", types, out, depth: 0 })
  }

  for (const [name, value] of Object.entries(specParams(spec))) {
    out.push({ path: `params.${name}`, type: literalType(value), origin: "params" })
  }

  for (const [name, raw] of Object.entries(asObject(asObject(spec.interface).inputs))) {
    expand({
      path: `input.${name}`,
      type: typeName(asObject(raw).type),
      origin: "input",
      types,
      out,
      depth: 0,
    })
  }

  for (const name of locals) out.push({ path: name, type: null, origin: "local" })

  out.push(...BUILT_INS)

  return out
}

interface ExpandInput {
  path: string
  type: string | null
  origin: ScopeEntry["origin"]
  types: Map<string, readonly { name: string; type: string }[]>
  out: ScopeEntry[]
  depth: number
}

function expand({ path, type, origin, types, out, depth }: ExpandInput): void {
  out.push({ path, type, origin })

  if (!type || depth >= MAX_DEPTH) return

  for (const field of types.get(type) ?? [])
    expand({
      path: `${path}.${field.name}`,
      type: field.type,
      origin,
      types,
      out,
      depth: depth + 1,
    })
}

function typeIndex(
  spec: JsonObject,
  namedTypes: readonly NamedTypeFields[],
): Map<string, readonly { name: string; type: string }[]> {
  const index = new Map<string, readonly { name: string; type: string }[]>()

  for (const named of namedTypes) index.set(named.name, named.fields)

  for (const [name, raw] of Object.entries(asObject(spec.types))) {
    const fields = Object.entries(asObject(asObject(raw).fields)).map(([field, def]) => ({
      name: field,
      type: typeName(asObject(def).type) ?? "unknown",
    }))

    index.set(`local.${name}`, fields)
  }

  return index
}

function typeName(value: JsonValue | undefined): string | null {
  return typeof value === "string" ? value : null
}

function literalType(value: JsonValue): string | null {
  if (typeof value === "number") return Number.isInteger(value) ? "int" : "decimal"

  if (typeof value === "boolean") return "bool"

  if (typeof value === "string") return "string"

  return null
}

/** The `ctx.<slot>` paths a node may save to (declared slots). */
export function ctxSlots(spec: JsonObject): string[] {
  return Object.keys(specContext(spec)).map((slot) => `ctx.${slot}`)
}

/** Ids a node field can refer to, from the document's own sections. */
interface DocumentRefs {
  responses: string[]
  prompts: string[]
  policies: string[]
  /** `local.<Name>` for each entry of `types`. */
  localTypes: string[]
  /** `interface.outcomes` (subgraphs). */
  outcomes: string[]
  /** `interface.outputs` names (subgraphs). */
  outputs: string[]
}

/** The ids node fields can refer to in `spec`, sorted where the order is free. */
export function documentRefs(spec: JsonObject): DocumentRefs {
  const iface = asObject(spec.interface)

  return {
    responses: Object.keys(specResponses(spec)).toSorted(),
    prompts: Object.keys(specPrompts(spec)).toSorted(),
    policies: Object.keys(asObject(spec.policies)).toSorted(),
    localTypes: Object.keys(asObject(spec.types))
      .map((name) => `local.${name}`)
      .toSorted(),
    outcomes: Array.isArray(iface.outcomes)
      ? iface.outcomes.filter((o): o is string => typeof o === "string")
      : [],
    outputs: Object.keys(asObject(iface.outputs)),
  }
}

/** A sort order that puts `first` ahead of every other key, then the rest alphabetically. */
function firstThenAlphabetical(first: string): (a: string, b: string) => number {
  return (a, b) => {
    if (a === first) return -1

    if (b === first) return 1

    return a.localeCompare(b)
  }
}

/**
 * The first template text of a response and its path (`text.<lang>.<channel>`, then
 * `fallback`; `en` and `default` first), or null when it has none.
 */
export function responseTemplate(
  spec: JsonObject,
  responseId: string,
): { text: string; path: string } | null {
  const response = specResponse(spec, responseId)
  const sections: [string, JsonObject][] = [
    ["text", asObject(response.text)],
    ["fallback", asObject(response.fallback)],
  ]

  for (const [section, byLanguage] of sections) {
    const languages = Object.keys(byLanguage).toSorted(firstThenAlphabetical("en"))

    for (const language of languages) {
      const byChannel = asObject(byLanguage[language])
      const channels = Object.keys(byChannel).toSorted(firstThenAlphabetical("default"))

      for (const channel of channels) {
        const text = byChannel[channel]

        if (typeof text === "string")
          return { text, path: `responses.${responseId}.${section}.${language}.${channel}` }
      }
    }
  }

  return null
}

/** The identifier being typed at `cursor` in `text` (for suggestions), with its start. */
export function tokenAt(text: string, cursor: number): { token: string; start: number } {
  let start = cursor

  while (start > 0 && /[A-Za-z0-9_.]/.test(text[start - 1] ?? "")) start--

  return { token: text.slice(start, cursor), start }
}
