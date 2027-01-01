/**
 * One-line summaries for the collapsed rule rows (ops read "When memory errors are high → Check the
 * memory", never a formula). Pure.
 */
import type { ScopeEntry } from "@/entities/flow"
import { plainPath } from "@/entities/flow"
import type { JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import { describeCondition, parseCondition } from "../../conditions"
import { detectValue } from "../../values/value-mode"

/** What a rule's result holds, in words: the text itself, a saved field's name, or "set by a formula". */
export function valueWords(value: JsonValue | undefined): string {
  if (value === undefined || value === null || value === "") return "nothing yet"

  const state = detectValue(value, "text")

  switch (state.mode) {
    case "text":
    case "number":
      return state.text === "" ? "nothing yet" : state.text
    case "bool":
      return state.text === "true" ? "Yes" : "No"
    case "field":
      return plainPath(state.text)
    case "unknown":
      return "unknown"
    case "formula":
    case "helper":
    case "list":
    case "param":
    case "template":
      return "set by a formula"
    default:
      return unreachable(state.mode)
  }
}

/** The condition of a rule as a phrase ("the error count is above 5"), or a plain stand-in. */
export function whenWords(when: string, fields: readonly ScopeEntry[]): string {
  if (when.trim() === "") return "no condition yet"

  const parsed = parseCondition(when)
  const words = parsed.ok ? describeCondition(parsed.condition, fields) : ""

  return words || "a custom rule"
}
