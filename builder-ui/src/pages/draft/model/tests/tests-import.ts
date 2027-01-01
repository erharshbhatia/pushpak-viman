/**
 * Tests brought in from a file (a `tests.yaml` as the builder exports it, `scenarios: [...]`),
 * a bare list of tests, or the JSON of a whole draft or version. Imported tests are added to the
 * ones the draft has; a test whose id is taken gets a free one, so nothing is overwritten. Pure.
 */
import { parse as parseYaml } from "yaml"

import { scenarioIdFor } from "@/features/test-from-chat"
import { isArray, isObject } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The tests read from a file, or why none could be read. */
export type TestsImport = { ok: true; scenarios: JsonValue[] } | { ok: false; error: string }

/** The tests in `text`, or why there are none. */
export function parseTests(text: string): TestsImport {
  if (text.trim() === "") return { ok: false, error: "The file is empty." }

  let parsed: unknown

  try {
    parsed = parseYaml(text, { schema: "core", uniqueKeys: true, maxAliasCount: 100 })
  } catch (error) {
    return {
      ok: false,
      error: `Not valid YAML or JSON: ${error instanceof Error ? error.message : String(error)}`,
    }
  }

  return testsIn(parsed)
}

/** The tests a parsed document holds: its `scenarios`, or the document when it is a list. */
export function testsIn(parsed: unknown): TestsImport {
  const list = listIn(parsed)

  if (list === null)
    return { ok: false, error: "No tests found: expected `scenarios:` with a list of tests." }

  const scenarios: JsonValue[] = list.filter(isMapping)

  if (scenarios.length === 0) return { ok: false, error: "The list of tests is empty." }

  if (scenarios.length !== list.length)
    return { ok: false, error: "Every test must be a mapping (id, title, script…)." }

  return { ok: true, scenarios }
}

/** The list of tests: the document when it is a list, else its `scenarios` list; else null. */
function listIn(parsed: unknown): unknown[] | null {
  if (isArray(parsed)) return parsed

  const scenarios = isObject(parsed) ? parsed.scenarios : undefined

  return isArray(scenarios) ? scenarios : null
}

/**
 * Whether a parsed item is a mapping. The YAML core schema (and JSON) yields JSON values only,
 * so a mapping read from the file is a JSON object.
 */
function isMapping(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value)
}

interface AddTestsInput {
  existing: readonly JsonValue[]
  incoming: readonly JsonValue[]
}

/** `existing` with `incoming` added after it; an id already used is replaced by a free one. */
export function addTests({ existing, incoming }: AddTestsInput): JsonValue[] {
  const out = [...existing]

  for (const test of incoming) {
    const object = asObject(test)
    const id = typeof object.id === "string" ? object.id : ""
    const taken = out.some((s) => asObject(s).id === id)
    const title =
      typeof object.title === "string" && object.title.trim() ? object.title : id || "Imported test"

    out.push(id && !taken ? test : { ...object, id: scenarioIdFor(id || title, out) })
  }

  return out
}
