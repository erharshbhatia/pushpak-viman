/**
 * The graph spec read as named types (graph-format.md §6, the engine's `graph/spec`).
 *
 * The spec arrives as JSON and is saved back as the same JSON, so these types are a read view:
 * each part keeps the stored object it came from (`stored`), unknown keys included, and nothing
 * here writes to it. Shapes the engine would reject read the way they always have: a section
 * that is not an object reads as empty, and a value that is no edge target is skipped.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** One entry of a guarded exit (`label: [{when, to}, …, {to}]`). */
export interface GuardedTarget {
  /** The guard, or null on the fallback entry. */
  when: string | null
  /** The node it goes to; "" when the entry names none. */
  to: string
  /** The entry as stored, unknown keys included. */
  stored: JsonObject
}

/** Where an exit goes: one node (`label: target`), or a guarded list of entries. */
export type EdgeTarget = { form: "single"; to: string } | { form: "list"; entries: GuardedTarget[] }

export interface NodeExit {
  label: string
  target: EdgeTarget
}

/** A stored edge value as a target, or null when it is none (not text and not a list). */
export function edgeTarget(value: JsonValue | undefined): EdgeTarget | null {
  if (typeof value === "string") return { form: "single", to: value }

  if (!Array.isArray(value)) return null

  return {
    form: "list",
    entries: value.map((raw) => {
      const stored = asObject(raw)

      return {
        when: typeof stored.when === "string" ? stored.when : null,
        to: typeof stored.to === "string" ? stored.to : "",
        stored,
      }
    }),
  }
}

/** A node's `edges` as exits, in stored order, skipping values that are no edge target. */
export function exitsOf(edges: JsonValue | undefined): NodeExit[] {
  return Object.entries(asObject(edges)).flatMap(([label, value]) => {
    const target = edgeTarget(value)

    return target ? [{ label, target }] : []
  })
}

/** The nodes an exit can go to, in entry order. */
export function targetsOf(target: EdgeTarget): string[] {
  return target.form === "single" ? [target.to] : target.entries.map((entry) => entry.to)
}

/** Text at `key` of a stored object, or null when it holds no text. */
function textAt(stored: JsonObject, key: string): string | null {
  const value = stored[key]

  return typeof value === "string" ? value : null
}

/** A node as stored, read: the fields many readers share, and the stored object for the rest. */
export interface NodeSpec {
  id: string
  /** The node type, or `UNKNOWN` when it names none. */
  type: string
  /** The author's name for the node (`title`), or null when it holds no text. */
  title: string | null
  exits: NodeExit[]
  /** The stored `edges` object, `{}` when it is none. */
  edges: JsonObject
  /** Where the node saves its result (`save_as`, e.g. `ctx.order`), or null when it holds no text. */
  saveAs: string | null
  /** The event source a `WAIT_EVENT` waits on (`source`), or null when it holds no text. */
  source: string | null
  /** The tool an `ACT` calls (`tool`), or null when it holds no text. */
  tool: string | null
  /** The graph a `SUBGRAPH` runs (`graph`, `id@version`), or null when it holds no text. */
  graph: string | null
  /** The outcome code a `COMPLETE` ends with (`outcome`), or null when it holds no text. */
  outcome: string | null
  /** The node as stored, unknown keys included. */
  stored: JsonObject
}

/** One stored node, read (a node that is not an object reads as empty). */
export function nodeSpec(id: string, raw: JsonValue | undefined): NodeSpec {
  const stored = asObject(raw)

  return {
    id,
    type: textAt(stored, "type") ?? "UNKNOWN",
    title: textAt(stored, "title"),
    exits: exitsOf(stored.edges),
    edges: asObject(stored.edges),
    saveAs: textAt(stored, "save_as"),
    source: textAt(stored, "source"),
    tool: textAt(stored, "tool"),
    graph: textAt(stored, "graph"),
    outcome: textAt(stored, "outcome"),
    stored,
  }
}

/** The spec's nodes, in stored order. */
export function specNodes(spec: JsonObject): NodeSpec[] {
  return Object.entries(asObject(spec.nodes)).map(([id, raw]) => nodeSpec(id, raw))
}

/** The node `id` as stored, or null when the spec has none by that id. */
export function specNode(spec: JsonObject, id: string): NodeSpec | null {
  const nodes = asObject(spec.nodes)

  return Object.hasOwn(nodes, id) ? nodeSpec(id, nodes[id]) : null
}

/** The spec's node ids, in stored order. */
export function nodeIds(spec: JsonObject): string[] {
  return Object.keys(asObject(spec.nodes))
}

/** Whether the spec has a node `id`. */
export function hasNode(spec: JsonObject, id: string): boolean {
  return Object.hasOwn(asObject(spec.nodes), id)
}

/** The graph header (`graph`), read: its id, title and kind, and the stored object. */
export interface GraphHeader {
  /** The graph id, or null when it holds no text. */
  id: string | null
  /** The workflow's name, or null when it holds no text. */
  title: string | null
  /** `SUBGRAPH` for a part, else the kind as stored; null when it holds no text. */
  kind: string | null
  /** The header as stored, unknown keys included. */
  stored: JsonObject
}

/** The spec's graph header (a header that is not an object reads as empty). */
export function specHeader(spec: JsonObject): GraphHeader {
  const stored = asObject(spec.graph)

  return {
    id: textAt(stored, "id"),
    title: textAt(stored, "title"),
    kind: textAt(stored, "kind"),
    stored,
  }
}

/** The declared context slots (`context`), by name; `{}` when the section is none. */
export function specContext(spec: JsonObject): JsonObject {
  return asObject(spec.context)
}

/** The declared slot `name` (`context.<name>`), `{}` when it is not declared. */
export function specSlot(spec: JsonObject, name: string): JsonObject {
  return asObject(specContext(spec)[name])
}

/** The graph's inputs (`params`), by name; `{}` when the section is none. */
export function specParams(spec: JsonObject): JsonObject {
  return asObject(spec.params)
}

/** The graph's replies (`responses`), by id; `{}` when the section is none. */
export function specResponses(spec: JsonObject): JsonObject {
  return asObject(spec.responses)
}

/** The reply `id` (`responses.<id>`), `{}` when there is none by that id. */
export function specResponse(spec: JsonObject, id: string): JsonObject {
  return asObject(specResponses(spec)[id])
}

/** The graph's model prompts (`prompts`), by id; `{}` when the section is none. */
export function specPrompts(spec: JsonObject): JsonObject {
  return asObject(spec.prompts)
}

/** The graph's defaults (`defaults`); `{}` when the section is none. */
export function specDefaults(spec: JsonObject): JsonObject {
  return asObject(spec.defaults)
}
