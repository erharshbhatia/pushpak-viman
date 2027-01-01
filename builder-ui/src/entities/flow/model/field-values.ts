/**
 * Text in an editor input ⇄ the JSON value stored in the graph document, per field kind. A
 * cleared field goes back to what an unset field is in the stored document: `null` if it was
 * stored as `null` (normalised graphs carry `null` for unset fields), otherwise the key is
 * removed. A field whose text is unchanged is never rewritten.
 */
import type { JsonValue } from "@/shared/lib/json"

/** `15m`, `1h30m`, `500ms`, `2.5s` (the engine's duration literal). */
export const DURATION_LITERAL = /^(?:\d+(?:\.\d+)?(?:ns|us|ms|s|m|h|d))+$/

/** What a cleared field becomes: `null` when it was stored as `null`, else absent. */
export function cleared(previous: JsonValue | undefined): JsonValue | undefined {
  return previous === null ? null : undefined
}

/** A field's value as editable text (`null`/absent → empty). */
export function textOf(value: JsonValue | undefined): string {
  if (value === undefined || value === null) return ""

  if (typeof value === "string") return value

  if (typeof value === "number" || typeof value === "boolean") return String(value)

  return JSON.stringify(value)
}

/** Plain text field: empty clears. */
export function textValue(text: string, previous: JsonValue | undefined): JsonValue | undefined {
  return text === "" ? cleared(previous) : text
}

/**
 * A CEL field (a YAML string expression, or a number/boolean literal used as a constant). A
 * literal stays a literal when the stored value was one and the text still reads as one.
 */
export function celValue(text: string, previous: JsonValue | undefined): JsonValue | undefined {
  if (text.trim() === "") return cleared(previous)

  if (typeof previous === "number" && /^-?\d+(\.\d+)?$/.test(text.trim()))
    return Number(text.trim())

  if (typeof previous === "boolean" && (text.trim() === "true" || text.trim() === "false")) {
    return text.trim() === "true"
  }

  return text
}

/** An integer or an expression (`max_attempts: 3` or `params.max_attempts`). */
export function intOrExprValue(
  text: string,
  previous: JsonValue | undefined,
): JsonValue | undefined {
  if (text.trim() === "") return cleared(previous)

  return /^-?\d+$/.test(text.trim()) ? Number(text.trim()) : text.trim()
}

/** A number field; text that is not a number is kept out (the input shows the error). */
export function numberValue(text: string, previous: JsonValue | undefined): JsonValue | undefined {
  if (text.trim() === "") return cleared(previous)

  const n = Number(text)

  return Number.isFinite(n) ? n : previous
}

/** A list of strings, or empty for anything else. */
export function stringsOf(value: JsonValue | undefined): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []
}

/** A key that does not clash with `taken` (`name`, `name_2`, ...). */
export function freeKey(base: string, taken: Iterable<string>): string {
  const used = new Set(taken)

  if (!used.has(base)) return base

  for (let n = 2; ; n++) if (!used.has(`${base}_${n}`)) return `${base}_${n}`
}
