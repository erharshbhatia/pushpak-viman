import { TRAVERSAL_STATUSES } from "@/entities/scenario"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

const object = (v: JsonValue | undefined): v is JsonObject =>
  v !== null && typeof v === "object" && !Array.isArray(v)
const nonempty = (v: JsonValue): v is string => typeof v === "string" && v.trim().length > 0
const count = (v: JsonValue): boolean => typeof v === "number" && Number.isSafeInteger(v) && v >= 0
const nodeName = (v: JsonValue): boolean =>
  typeof v === "string" && /^[a-z][a-z0-9_]*(\/[a-z][a-z0-9_]*)*$/.test(v)
const safeKey = (key: string) =>
  key.length > 0 &&
  !key.split(".").some((part) => ["__proto__", "prototype", "constructor", ""].includes(part))
const validJson = (value: JsonValue): boolean =>
  value === null ||
  typeof value === "string" ||
  typeof value === "boolean" ||
  (typeof value === "number" && Number.isFinite(value)) ||
  (Array.isArray(value)
    ? value.every(validJson)
    : typeof value === "object" && Object.values(value).every(validJson))

interface RemoveExpectationInput {
  scenario: JsonValue
  entryIndex: number | null
  check: string
}

/** The scenario without the check `check` at script entry `entryIndex`, or null when it can't. */
export function removeExpectation({
  scenario,
  entryIndex,
  check,
}: RemoveExpectationInput): JsonObject | null {
  if (
    !object(scenario) ||
    !Array.isArray(scenario.script) ||
    entryIndex === null ||
    !Number.isSafeInteger(entryIndex) ||
    entryIndex < 0 ||
    !safeKey(check)
  )
    return null

  const entry = scenario.script[entryIndex]

  if (!object(entry) || Object.keys(entry).length !== 1 || !object(entry.expect)) return null

  const target = entry.expect
  let field = check

  if (typeof target.root === "string" && field.startsWith(`${target.root}.`))
    field = field.slice(target.root.length + 1)

  if (field === "reply") field = "says"

  if (
    !["cursor", "status", "last_edge", "says", "never_says", "ctx", "binding"].includes(field) ||
    !Object.hasOwn(target, field) ||
    Object.hasOwn(target, "reply")
  )
    return null

  const next = { ...target }

  delete next[field]
  const keep = Object.keys(next).some((key) => key !== "root")

  if (!keep && scenario.script.length === 1) return null

  return {
    ...scenario,
    script: scenario.script.flatMap((item, i) => {
      if (i !== entryIndex) return [item]

      return keep ? [{ expect: next }] : []
    }),
  }
}

interface ApplyExpectationInput {
  scenario: JsonValue
  entryIndex: number | null
  check: string
  suggestedValue: JsonValue
}

/**
 * The scenario with check `check` at script entry `entryIndex` (its `assert` when null) set to
 * `suggestedValue`, or null when that is not a schema-valid check. Rendered evidence is never
 * parsed, and an action never becomes a check.
 */
export function applyExpectation({
  scenario,
  entryIndex,
  check,
  suggestedValue,
}: ApplyExpectationInput): JsonObject | null {
  if (
    !object(scenario) ||
    !Array.isArray(scenario.script) ||
    !safeKey(check) ||
    !validJson(suggestedValue)
  )
    return null

  const script = scenario.script
  let target: JsonObject

  if (entryIndex === null) {
    if (scenario.assert !== undefined && !object(scenario.assert)) return null

    target = object(scenario.assert) ? scenario.assert : {}
  } else {
    if (!Number.isSafeInteger(entryIndex) || entryIndex < 0 || entryIndex >= script.length)
      return null

    const entry = script[entryIndex]

    if (!object(entry) || Object.keys(entry).length !== 1 || !object(entry.expect)) return null

    target = entry.expect
  }

  let field = check

  if (entryIndex !== null && typeof target.root === "string" && field.startsWith(`${target.root}.`))
    field = field.slice(target.root.length + 1)

  if (field === "reply") field = "says"

  let patch: JsonObject | null = null
  const mapFields =
    entryIndex === null
      ? ["outcomes", "tool_calls", "visit_count", "decisions", "created"]
      : ["ctx"]
  const dot = field.indexOf(".")
  const map = dot < 0 ? field : field.slice(0, dot)
  const key = dot < 0 ? null : field.slice(dot + 1)

  const validMapValue = (v: JsonValue) => {
    if (map === "ctx") return true

    return ["outcomes", "decisions"].includes(map) ? nonempty(v) : count(v)
  }
  const validMapKey = (k: string) =>
    safeKey(k) &&
    (map === "outcomes" ? /^[a-z][a-z0-9_]*$/.test(k) : map !== "visit_count" || nodeName(k))

  if (mapFields.includes(map)) {
    if (target[map] !== undefined && !object(target[map])) return null

    if (key !== null) {
      if (!validMapKey(key) || !validMapValue(suggestedValue)) return null

      patch = { [map]: { ...(object(target[map]) ? target[map] : {}), [key]: suggestedValue } }
    } else if (
      object(suggestedValue) &&
      Object.keys(suggestedValue).length > 0 &&
      Object.entries(suggestedValue).every(([k, v]) => validMapKey(k) && validMapValue(v))
    ) {
      patch = { [map]: suggestedValue }
    }
  } else if (entryIndex === null) {
    if (field === "outcome" && nonempty(suggestedValue)) patch = { outcome: suggestedValue }

    if (
      field === "visited" &&
      Array.isArray(suggestedValue) &&
      suggestedValue.length > 0 &&
      suggestedValue.every(nodeName)
    )
      patch = { visited: suggestedValue }
  } else {
    if (
      (field === "cursor" &&
        nodeName(suggestedValue) &&
        typeof suggestedValue === "string" &&
        !/^(none|null|ended|finished)$/i.test(suggestedValue)) ||
      (field === "last_edge" && nonempty(suggestedValue))
    )
      patch = { [field]: suggestedValue }

    if (
      field === "status" &&
      typeof suggestedValue === "string" &&
      isOneOf(TRAVERSAL_STATUSES, suggestedValue)
    )
      patch = { status: suggestedValue }

    if (field === "says") {
      if (
        typeof suggestedValue === "string" &&
        suggestedValue.trim() &&
        (!Array.isArray(target.says) || target.says.length <= 1)
      )
        patch = { says: [suggestedValue] }
      else if (
        Array.isArray(suggestedValue) &&
        suggestedValue.length > 0 &&
        suggestedValue.every(nonempty)
      )
        patch = { says: suggestedValue }
    }

    if (
      field === "binding" &&
      object(suggestedValue) &&
      typeof suggestedValue.act === "string" &&
      /^[A-Z][A-Z_]*$/.test(suggestedValue.act) &&
      Object.keys(suggestedValue).every((k) => k === "act" || k === "target") &&
      (suggestedValue.target === undefined ||
        suggestedValue.target === null ||
        nonempty(suggestedValue.target))
    )
      patch = { binding: suggestedValue }
  }

  if (!patch) return null

  const next = { ...target, ...patch }

  return entryIndex === null
    ? { ...scenario, assert: next }
    : {
        ...scenario,
        script: script.map((entry, i) => (i === entryIndex ? { expect: next } : entry)),
      }
}
