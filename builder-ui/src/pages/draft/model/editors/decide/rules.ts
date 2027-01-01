/**
 * DECIDE's rules inside the node: the decision table the node
 * reads lives in `policies.<id>`, but the author edits it in the node, with no trip to
 * Settings. The policy is created on the first edit with a generated id (the node's name) and
 * one result column; rules get generated ids (`R1`, `R2`…). A column's type follows the values
 * the rules give it when all of them are plain (text, a number, yes/no), so the author never
 * declares one. The table itself is `model/settings/policy-table.ts` (shared with Settings → Policies).
 * Engine-generic. Pure.
 */

import { NUMBER_LITERAL, parseStringLiteral, slugOf, uniqueId } from "@/entities/flow"
import { policyTable } from "@/pages/draft/model/settings/policy-table"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The column a DECIDE's rules give their result in. */
export const RESULT_COLUMN = "result"
const PLAIN_TYPES = new Set(["string", "bool", "int", "decimal"])

interface PolicyIdForInput {
  nodeId: string
  config: JsonObject
  spec: JsonObject
}

/** The id of the policy DECIDE `nodeId` keeps its rules in: its own, or a new one named after it. */
export function policyIdFor({ nodeId, config, spec }: PolicyIdForInput): string {
  if (typeof config.policy === "string" && config.policy !== "") return config.policy

  return uniqueId(
    slugOf({ name: nodeId, fallback: "decision" }),
    Object.keys(asObject(spec.policies)),
  )
}

/** A new policy: one text result, no rules yet, nothing when data is missing. */
export function newPolicy(): JsonObject {
  return {
    output: { [RESULT_COLUMN]: { type: "string", required: true } },
    rules: [],
    on_unknown: null,
  }
}

/** The plain type a literal value has, or null for a formula. */
export function literalType(value: JsonValue | undefined): string | null {
  if (typeof value === "boolean") return "bool"

  if (typeof value === "number") return Number.isInteger(value) ? "int" : "decimal"

  if (typeof value !== "string") return null

  const text = value.trim()

  if (text === "true" || text === "false") return "bool"

  if (NUMBER_LITERAL.test(text)) return text.includes(".") ? "decimal" : "int"

  return parseStringLiteral(text) !== null ? "string" : null
}

/** The one type every value has (ints widen to decimal), or null when they differ or one is a formula. */
export function commonType(values: readonly JsonValue[]): string | null {
  let found: string | null = null

  for (const value of values) {
    const type = literalType(value)

    if (type === null) return null

    if (found === null || found === type) found = type
    else if ((found === "int" && type === "decimal") || (found === "decimal" && type === "int"))
      found = "decimal"
    else return null
  }

  return found
}

/**
 * The policy with each plain column typed by its values: a column declared as text, a number
 * or yes/no (or not declared) takes the type all its values share. Other declared types (an
 * enum, a named type) are the author's and stay.
 */
export function withInferredTypes(policy: JsonObject): JsonObject {
  const table = policyTable(policy)
  const output: JsonObject = { ...asObject(policy.output) }
  let changed = false

  for (const column of table.columns) {
    const declared = asObject(output[column])
    const type = typeof declared.type === "string" ? declared.type : null

    if (type !== null && !PLAIN_TYPES.has(type)) continue

    const values = [...table.rows.map((r) => r.then[column]), table.onUnknown?.[column]].filter(
      (v): v is JsonValue => v !== undefined && v !== null,
    )
    const inferred = values.length > 0 ? commonType(values) : null
    const next = inferred ?? type ?? "string"

    if (next !== type || !(column in output)) {
      output[column] = { required: true, ...declared, type: next }
      changed = true
    }
  }

  return changed ? { ...policy, output } : policy
}

/** A new result column named from `name` (unique among the columns). */
export function columnId(name: string, columns: readonly string[]): string {
  return uniqueId(slugOf({ name, fallback: RESULT_COLUMN }), columns)
}
