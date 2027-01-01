/**
 * Which parts of a scenario the forms can edit: every script entry kind, every
 * `expect` check and every `assert` check the simulator supports (graph-format §12;
 * simulator/spec), as long as the values have the shapes the checker accepts. Anything else (an
 * unknown key, a ctx value that is a list or an object) opens as JSON, so nothing is lost. The
 * editor and the "no stored scenario needs JSON" test both ask these predicates. Pure.
 */

import { parseFixture, entryKind, isGenerated } from "@/entities/scenario"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import type { ValueKind } from "./positions"

/** The keys a scenario form edits; any other key opens the scenario as JSON. */
export const SCENARIO_KEYS = [
  "id",
  "title",
  "fixture",
  "input",
  "contact",
  "script",
  "assert",
  "repeat",
  "generated",
] as const
/** The checks the "Bot should be" form edits. */
export const EXPECT_KEYS = [
  "status",
  "cursor",
  "last_edge",
  "says",
  "never_says",
  "ctx",
  "binding",
  "root",
] as const
/** The end-of-scenario checks the assert form edits. */
export const ASSERT_KEYS = [
  "outcome",
  "outcomes",
  "visited",
  "visit_count",
  "tool_calls",
  "decisions",
  "created",
] as const
/** The fields the contact form edits. */
export const CONTACT_KEYS = ["channel", "mobile", "conversation", "new"] as const
/** The named fields of a system update; any other field must hold a single value. */
export const EVENT_KEYS = ["source", "key", "status", "payload"] as const

/** Dialogue acts a turn can be bound with (`expect.binding.act`). */
export const BINDING_ACTS = [
  "ANSWER",
  "NEW_INTENT",
  "RESUME",
  "CORRECTION",
  "CANCEL",
  "HUMAN_REQUEST",
  "SMALL_TALK",
  "UNCLEAR",
] as const

/** Record kinds the mock world counts (`assert.created`). */
export const CREATED_KINDS = ["tickets", "operations", "quota_requests", "feedback"] as const

const isObject = (v: JsonValue | undefined): v is JsonObject =>
  v !== null && typeof v === "object" && !Array.isArray(v)
const isText = (v: JsonValue | undefined): boolean => typeof v === "string"
const isScalar = (v: JsonValue | undefined): boolean =>
  typeof v === "string" || typeof v === "number" || typeof v === "boolean"
const isCount = (v: JsonValue | undefined): v is number =>
  typeof v === "number" && Number.isInteger(v) && v >= 0
const onlyKeys = (o: JsonObject, keys: readonly string[]): boolean =>
  Object.keys(o).every((k) => keys.includes(k))

interface OptionalInput {
  o: JsonObject
  key: string
  test: (v: JsonValue | undefined) => boolean
}

const optional = ({ o, key, test }: OptionalInput): boolean => o[key] === undefined || test(o[key])
const textList = (v: JsonValue | undefined): boolean => Array.isArray(v) && v.every(isText)
const mapOf = (v: JsonValue | undefined, test: (v: JsonValue | undefined) => boolean): boolean =>
  isObject(v) && Object.values(v).every(test)

interface PutInput {
  object: JsonObject
  key: string
  value: JsonValue | undefined
}

/** `object` with `key` set, or removed when `value` is undefined (other keys kept, in order). */
export function put({ object, key, value }: PutInput): JsonObject {
  const next = { ...object }

  if (value === undefined) delete next[key]
  else next[key] = value

  return next
}

/** Typed text as a stored value: blank text leaves the field out. */
export const optionalText = (text: string): JsonValue | undefined =>
  text.trim() === "" ? undefined : text

/** A stored value as its text field shows it: text as is, anything else empty. */
export const textValue = (v: JsonValue | undefined) => (typeof v === "string" ? v : "")

interface RenameKeyInput {
  object: JsonObject
  key: string
  next: string
}

/** `object` with `key` renamed to `next`, keeping the order of the keys; null when `next` is taken. */
export function renameKey({ object, key, next }: RenameKeyInput): JsonObject | null {
  if (key === next) return object

  if (Object.hasOwn(object, next)) return null

  return Object.fromEntries(Object.entries(object).map(([k, v]) => [k === key ? next : k, v]))
}

/** A scalar shown as text (`7400`, `true`, `UPI`); anything else as empty. */
export function scalarText(v: JsonValue | undefined): string {
  if (typeof v === "string") return v

  return typeof v === "number" || typeof v === "boolean" ? String(v) : ""
}

/** How a `user` entry is edited: typed text, a tapped button, or an attachment. */
export type UserMode = "says" | "taps" | "attachment"

/** How the form edits a `user` entry, or null when only JSON can hold it. */
export function userMode(entry: JsonObject): UserMode | null {
  const user = entry.user

  if (typeof user === "string" || hasReading(entry)) return "says"

  if (!isObject(user) || Object.keys(user).length !== 1) return null

  if (typeof user.button === "string" || typeof user.button === "number") return "taps"

  if (typeof user.attachment === "string") return "attachment"

  return null
}

/**
 * Whether the test gives what the AI reads in the typed words (`user: {text, model: {…}}`), so no
 * AI is asked for that message.
 */
export function hasReading(entry: JsonObject): boolean {
  const user = entry.user

  return (
    isObject(user) &&
    onlyKeys(user, ["text", "model"]) &&
    typeof user.text === "string" &&
    isObject(user.model)
  )
}

/** The entry with other words; a reading the test gives is kept. */
export function withSaid(entry: JsonObject, text: string): JsonObject {
  return { user: hasReading(entry) ? { ...asObject(entry.user), text } : text }
}

/** The tapped button id (YAML may carry `{button: 1}`; ids are text). */
export function buttonId(entry: JsonObject): string {
  const button = asObject(entry.user).button

  if (typeof button === "number") return String(button)

  return typeof button === "string" ? button : ""
}

/** Whether the "Bot should be" form can hold this `expect` (else it opens as JSON). */
export function expectFits(value: JsonValue | undefined): boolean {
  if (!isObject(value) || !onlyKeys(value, EXPECT_KEYS)) return false

  const binding = value.binding

  return (
    ["status", "cursor", "last_edge", "root"].every((k) =>
      optional({ o: value, key: k, test: isText }),
    ) &&
    optional({ o: value, key: "says", test: textList }) &&
    optional({ o: value, key: "never_says", test: textList }) &&
    optional({ o: value, key: "ctx", test: (v) => mapOf(v, isScalar) }) &&
    (binding === undefined ||
      (isObject(binding) &&
        onlyKeys(binding, ["act", "target"]) &&
        isText(binding.act) &&
        optional({ o: binding, key: "target", test: isText })))
  )
}

/** Whether the assert form can hold this `assert` (else it opens as JSON). */
export function assertFits(value: JsonValue | undefined): boolean {
  if (value === undefined) return true

  if (!isObject(value) || !onlyKeys(value, ASSERT_KEYS)) return false

  return (
    optional({ o: value, key: "outcome", test: isText }) &&
    optional({ o: value, key: "outcomes", test: (v) => mapOf(v, isText) }) &&
    optional({ o: value, key: "visited", test: textList }) &&
    optional({ o: value, key: "visit_count", test: (v) => mapOf(v, isCount) }) &&
    optional({ o: value, key: "tool_calls", test: (v) => mapOf(v, isCount) }) &&
    optional({ o: value, key: "decisions", test: (v) => mapOf(v, isText) }) &&
    optional({ o: value, key: "created", test: (v) => mapOf(v, isCount) })
  )
}

/** Whether the contact form can hold this contact (else it opens as JSON). */
export function contactFits(value: JsonValue | undefined): boolean {
  if (value === undefined) return true

  return (
    isObject(value) &&
    onlyKeys(value, CONTACT_KEYS) &&
    ["channel", "mobile", "conversation"].every((k) =>
      optional({ o: value, key: k, test: isText }),
    ) &&
    optional({ o: value, key: "new", test: (v) => typeof v === "boolean" })
  )
}

/** Whether the event form can hold this system update (else it opens as JSON). */
export function eventFits(value: JsonValue | undefined): boolean {
  if (!isObject(value)) return false

  const extra = Object.keys(value).filter((k) => !isOneOf(EVENT_KEYS, k))

  return (
    ["source", "key", "status"].every((k) => optional({ o: value, key: k, test: isText })) &&
    optional({ o: value, key: "payload", test: (v) => mapOf(v, isScalar) }) &&
    extra.every((k) => isScalar(value[k]))
  )
}

/** Whether the forms can edit this script entry (else it opens as JSON). */
export function entryFits(entry: JsonValue): boolean {
  const kind = entryKind(entry)
  const object = asObject(entry)

  switch (kind) {
    case "user":
      return userMode(object) !== null
    case "expect":
      return expectFits(object.expect)
    case "advance":
      return (
        typeof object.advance === "string" ||
        (typeof object.advance === "number" && object.advance > 0)
      )
    case "event":
      return eventFits(object.event)
    case "contact":
      return contactFits(object.contact)
    case "fault": {
      const fault = object.fault

      return (
        isObject(fault) &&
        onlyKeys(fault, ["tool", "kind", "times"]) &&
        optional({ o: fault, key: "tool", test: isText }) &&
        optional({ o: fault, key: "kind", test: isText }) &&
        optional({ o: fault, key: "times", test: (v) => isCount(v) && v >= 1 })
      )
    }

    case "crash":
      return object.crash === "worker"
    case null:
      return false
    default:
      return unreachable(kind)
  }
}

/** Whether the scenario's own fields (id, title, fixture, contact, repeat) fit the form. */
export function scenarioOwnFits(scenario: JsonValue): boolean {
  const s = asObject(scenario)

  return (
    onlyKeys(s, SCENARIO_KEYS) &&
    ["id", "title"].every((k) => optional({ o: s, key: k, test: isText })) &&
    optional({ o: s, key: "fixture", test: (value) => parseFixture(value) !== null }) &&
    optional({ o: s, key: "input", test: (value) => value === null || isObject(value) }) &&
    (s.generated === undefined || isGenerated(s)) &&
    Array.isArray(s.script) &&
    contactFits(s.contact) &&
    optional({ o: s, key: "repeat", test: (v) => isCount(v) && v >= 1 })
  )
}

/** Every place in a scenario that would open as JSON (`script[3]`, `assert`, `scenario`). */
export function jsonFallbacks(scenario: JsonValue): string[] {
  const s = asObject(scenario)
  const out: string[] = []

  if (!scenarioOwnFits(scenario)) out.push("scenario")

  if (!assertFits(s.assert)) out.push("assert")

  const script = Array.isArray(s.script) ? s.script : []

  script.forEach((entry, i) => {
    if (!entryFits(entry)) out.push(`script[${i}]`)
  })

  return out
}

/** "One phrase per line" text ↔ a list (blank lines dropped, so commas inside a phrase stay). */
export function linesToList(text: string): string[] {
  return text.split("\n").flatMap((line) => {
    const phrase = line.trim()

    return phrase ? [phrase] : []
  })
}

/** A list of phrases as lines of text, one per line; anything not text is left out. */
export function listToLines(value: JsonValue | undefined): string {
  return Array.isArray(value)
    ? value.filter((v): v is string => typeof v === "string").join("\n")
    : ""
}

/** The value kind a stored saved value has; null when it is not text, a number or a boolean. */
export function kindOfValue(value: JsonValue | undefined): ValueKind | null {
  if (typeof value === "number") return "number"

  if (typeof value === "boolean") return "bool"

  if (typeof value === "string") return "text"

  return null
}

/** A saved value typed in the form, stored as its kind; a number that does not parse stays text. */
export function valueFromText(text: string, kind: ValueKind): JsonValue {
  if (kind === "bool") return text === "true"

  if (kind === "number") {
    const n = Number(text)

    return text.trim() !== "" && Number.isFinite(n) ? n : text
  }

  return text
}

/** An event's payload values: inline extra keys (`{source, key, status, amount: 10}`) and `payload`. */
export function eventPayload(event: JsonObject): JsonObject {
  const extra = Object.fromEntries(Object.entries(event).filter(([k]) => !isOneOf(EVENT_KEYS, k)))

  return { ...asObject(event.payload), ...extra }
}

interface WithEventPayloadInput {
  event: JsonObject
  payload: JsonObject
}

/** `event` with its payload replaced: kept in `payload` if the event used it, else inline. */
export function withEventPayload({ event, payload }: WithEventPayloadInput): JsonObject {
  const base = Object.fromEntries(
    Object.entries(event).filter(([k]) => isOneOf(EVENT_KEYS, k) && k !== "payload"),
  )

  if (event.payload !== undefined) return Object.keys(payload).length ? { ...base, payload } : base

  return { ...base, ...payload }
}

interface WithCreatedInput {
  assert: JsonObject
  created: JsonObject
}

/** `assert` with `created` replaced; an empty table drops the key. */
export function withCreated({ assert, created }: WithCreatedInput): JsonObject {
  const next: JsonObject = { ...assert }

  delete next.created

  if (Object.keys(created).length) next.created = created

  return next
}
