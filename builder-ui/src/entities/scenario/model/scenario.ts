import { defined } from "@/shared/lib/defined"
/**
 * Scenarios as the draft stores them (`scenarios[]`, the `tests.yaml` shape, graph-format §12):
 * `{id, title, fixture?, contact?, script[], assert?, repeat?}`, each script entry a mapping
 * with exactly one key (`user`, `advance`, `expect`, `event`, `fault`, `contact`, `crash`).
 * Edits return new values that keep every key they do not touch. Pure: no React.
 */
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

/** The kinds of script entry, in the order the editor offers them. */
export const ENTRY_KINDS = [
  "user",
  "expect",
  "advance",
  "event",
  "fault",
  "contact",
  "crash",
] as const

/** Whether the scenario was generated from a path through the graph. */
export function isGenerated(scenario: JsonValue): boolean {
  const generated = asObject(asObject(scenario).generated)

  return (
    typeof generated.path_id === "string" &&
    generated.path_id.trim() !== "" &&
    (generated.criterion === "EDGES" || generated.criterion === "SIMPLE_PATHS")
  )
}

export type EntryKind = (typeof ENTRY_KINDS)[number]

/** Traversal statuses an `expect.status` can name (engine `TraversalStatus`). */
export const TRAVERSAL_STATUSES = [
  "RUNNING",
  "AWAITING_INPUT",
  "WAITING_EVENT",
  "WAITING_TIMER",
  "WAITING_HUMAN",
  "COMPLETED",
  "FAILED",
  "CANCELLED",
] as const

/** The kind of a script entry, or null when it is not a one-key mapping of a known kind. */
export function entryKind(entry: JsonValue): EntryKind | null {
  const keys = Object.keys(asObject(entry))

  if (keys.length !== 1) return null

  const key = keys[0]

  return isOneOf(ENTRY_KINDS, key) ? key : null
}

/** What a new entry can start from in this graph (never a value that fails by itself). */
export interface EntryDefaults {
  /** The system the graph waits on for updates (its first WAIT_EVENT's source). */
  eventSource?: string | null
  /** The record that update is about, read from the test's own saved values (`$ticket.ticket_id`). */
  eventKey?: string | null
}

/**
 * A fresh entry of `kind`. A check starts with nothing checked (every
 * field "any", the author picks what matters), and an update starts from the system the graph
 * waits on with no key typed: it goes to the record the test created.
 */
export function newEntry(kind: EntryKind, defaults: EntryDefaults = {}): JsonObject {
  switch (kind) {
    case "user":
      return { user: "" }
    case "expect":
      return { expect: {} }
    case "advance":
      return { advance: "1h" }
    case "event": {
      const event: JsonObject = { source: defaults.eventSource ?? "" }

      if (defaults.eventKey) event.key = defaults.eventKey

      return { event }
    }

    case "fault":
      return { fault: { tool: "", kind: "timeout" } }
    case "contact":
      return { contact: { new: true } }
    case "crash":
      return { crash: "worker" }
    default:
      return unreachable(kind)
  }
}

interface NewScenarioInput {
  existing: readonly JsonValue[]
  spec?: JsonObject
  channel?: string
}

/**
 * A new scenario with an id unique among `existing` (`new_test`, `new_test_2`, …). With the
 * graph's spec it opens the way a customer would, with the first example phrase of the graph's
 * first intent; otherwise its script starts empty.
 */
export function newScenario({ existing, spec, channel }: NewScenarioInput): JsonObject {
  // The id is made from the name, unique among the tests.
  const ids = new Set(existing.map((s) => asObject(s).id))
  let id = "new_test"

  for (let n = 2; ids.has(id); n++) id = `new_test_${n}`

  const opening = spec ? firstPhrase(spec) : null

  const scenario: JsonObject = { id, title: "New test" }

  // A channel customers use; without one the test runs in the test console.
  if (channel) scenario.contact = { channel }

  scenario.script = opening ? [{ user: opening }] : []

  return scenario
}

/** The first example phrase of the graph's first intent, if it has one. */
export function firstPhrase(spec: JsonObject): string | null {
  const intents = Array.isArray(spec.intents) ? spec.intents : []
  const examples = asObject(asObject(intents[0]).examples)
  // English first: stored documents do not keep the order of their languages.
  const ordered = [examples.en, ...Object.values(examples)]

  for (const list of ordered)
    if (Array.isArray(list) && typeof list[0] === "string" && list[0].trim()) return list[0].trim()

  return null
}

/** A scenario's id, else its place in the list (`#2`). */
export function scenarioId(scenario: JsonValue, index: number): string {
  const id = asObject(scenario).id

  return typeof id === "string" && id ? id : `#${index + 1}`
}

export function scriptOf(scenario: JsonValue): JsonValue[] {
  const script = asObject(scenario).script

  return Array.isArray(script) ? script : []
}

interface ReplaceAtInput<T> {
  items: readonly T[]
  index: number
  value: T
}

export function replaceAt<T>({ items, index, value }: ReplaceAtInput<T>): T[] {
  return items.map((item, i) => (i === index ? value : item))
}

export function removeAt<T>(items: readonly T[], index: number): T[] {
  return items.filter((_, i) => i !== index)
}

interface MoveInput<T> {
  items: readonly T[]
  index: number
  delta: -1 | 1
}

/** `items` with the one at `index` moved one place up or down (unchanged at an end). */
export function move<T>({ items, index, delta }: MoveInput<T>): T[] {
  const target = index + delta

  if (target < 0 || target >= items.length) return [...items]

  const next = [...items]

  ;[next[index], next[target]] = [
    defined(next[target], "next[target]"),
    defined(next[index], "next[index]"),
  ]

  return next
}

/**
 * Diagnostics from `/validate/scenarios` carry YAML paths rooted at `scenarios[i]`
 * (`scenarios[1].script[0]`); this is the scenario index a path points into, or null for a
 * finding about the whole list (`scenarios`).
 */
export function scenarioIndexOf(yamlPath: string): number | null {
  const match = /^scenarios\[(\d+)\]/.exec(yamlPath)

  return match ? Number(match[1]) : null
}

/** Duration text (`16m`) or seconds (int) of an `advance` entry. */
export function advanceText(entry: JsonObject): string {
  const value = entry.advance

  if (typeof value === "number") return `${value}s`

  return typeof value === "string" ? value : ""
}

/**
 * The words a `user` entry types, or null for a tap or a file: plain text, or `{text, model}` when
 * the test also gives what the AI reads in them.
 */
export function typedText(user: JsonValue | undefined): string | null {
  if (typeof user === "string") return user

  const text = asObject(user).text

  return typeof text === "string" ? text : null
}
