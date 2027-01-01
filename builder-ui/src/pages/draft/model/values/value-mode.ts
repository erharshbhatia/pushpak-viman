/**
 * Value modes: a
 * CEL value field shown as Text, Number, Yes/No, a saved field, a parameter, text joined with
 * fields (`template.ts`), a list of texts, a list/number/choice helper (`helpers.ts`), nothing
 * (`UNKNOWN`), or a formula. `detectValue` reads a stored value into a mode and the text its
 * input shows; `encodeValue` writes the text back. A stored value is given a non-formula mode
 * only when encoding it again gives the identical value, so opening and leaving a field never
 * rewrites it (unit-tested over every value field of the stored-graph fixtures).
 */

import {
  FIELD_PATH,
  NUMBER_LITERAL,
  PARAM_PATH,
  parseStringList,
  parseStringLiteral,
  quoteString,
  stringListLiteral,
  celValue,
  cleared,
  textOf,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import type { JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import { readHelper } from "./helpers"
import { encodeTemplate, readTemplate } from "./template"

/** Every way of giving a value, in the mode dropdown's order. */
export const VALUE_MODES = [
  "text",
  "template",
  "number",
  "bool",
  "field",
  "param",
  "list",
  "helper",
  "unknown",
  "formula",
] as const
export type ValueMode = (typeof VALUE_MODES)[number]

/** The mode dropdown's words for each way of giving a value. */
export const MODE_LABELS = {
  text: "Text",
  template: "Text with fields",
  number: "Number",
  bool: "Yes/No",
  field: "From a saved field",
  param: "Parameter",
  list: "List of texts",
  helper: "Helper (lists, numbers, if/then)",
  unknown: "Nothing (unknown)",
  formula: "Formula",
} as const satisfies Record<ValueMode, string>

/** Ways of giving a value that sit under "Advanced" in the mode list. */
export const ADVANCED_MODES: readonly ValueMode[] = ["param", "helper", "unknown", "formula"]

/** `UNKNOWN`: the engine's "no value" (graph-format §5.4), e.g. to clear a saved field. */
export const UNKNOWN_VALUE = "UNKNOWN"

/** A value read into a mode, with the text the mode's input shows. */
export interface ValueState {
  mode: ValueMode
  /** What the mode's input shows: the unquoted text, the number, `true`/`false`, the path, the
   * parameter name (without `params.`), the template (`Hi {{ctx.name}}`), the list's items one
   * per line, or the source (helper, formula). */
  text: string
}

/**
 * The ways of giving a value that fit the type an input expects: text for
 * text, a number for numbers, yes/no for yes/no, a list for a list of texts, and a saved field
 * or a formula for anything; an unknown type allows every way.
 */
export function modesFor(expectedType: string | null | undefined): readonly ValueMode[] {
  const type = (expectedType ?? "").replace(/\s+/g, "")

  if (type === "") return VALUE_MODES

  if (type === "string" || type.startsWith("enum["))
    return ["text", "template", "field", "param", "helper", "unknown", "formula"]

  if (type === "int" || type === "decimal")
    return ["number", "field", "param", "helper", "unknown", "formula"]

  if (type === "bool") return ["bool", "field", "param", "helper", "unknown", "formula"]

  if (type === "list<string>") return ["list", "field", "helper", "unknown", "formula"]

  if (type.startsWith("list<") || type === "list") return ["field", "helper", "unknown", "formula"]

  return ["field", "helper", "unknown", "formula"]
}

/** The mode an empty field starts in, from the type it expects (when known). */
export function defaultModeFor(expectedType: string | null | undefined): ValueMode {
  const type = (expectedType ?? "").trim()

  if (type === "string" || type.startsWith("enum[")) return "text"

  if (type === "int" || type === "decimal") return "number"

  if (type === "bool") return "bool"

  if (type === "") return "formula"

  return "field"
}

/** Read a stored value. Empty values take `fallback`. */
export function detectValue(
  value: JsonValue | undefined,
  fallback: ValueMode = "formula",
): ValueState {
  if (value === undefined || value === null || value === "") return { mode: fallback, text: "" }

  if (typeof value === "number") return { mode: "number", text: String(value) }

  if (typeof value === "boolean") return { mode: "bool", text: String(value) }

  if (typeof value !== "string") return { mode: "formula", text: JSON.stringify(value) }

  const candidates = candidatesOf(value)

  for (const state of candidates) {
    if (sameValue(encodeValue({ mode: state.mode, text: state.text, previous: value }), value))
      return state
  }

  return { mode: "formula", text: value }
}

function candidatesOf(source: string): ValueState[] {
  const out: ValueState[] = []
  const text = parseStringLiteral(source)

  if (text !== null) out.push({ mode: "text", text })

  if (NUMBER_LITERAL.test(source)) out.push({ mode: "number", text: source })

  if (source === "true" || source === "false") out.push({ mode: "bool", text: source })

  const param = PARAM_PATH.exec(source)

  if (param) out.push({ mode: "param", text: defined(param[1], "param[1]") })

  if (FIELD_PATH.test(source)) out.push({ mode: "field", text: source })

  const items = parseStringList(source)

  if (items !== null && items.every((i) => !i.includes("\n") && i === i.trim() && i !== ""))
    out.push({ mode: "list", text: items.join("\n") })

  if (source === UNKNOWN_VALUE) out.push({ mode: "unknown", text: "" })

  const template = readTemplate(source)

  if (template !== null) out.push({ mode: "template", text: template })

  if (readHelper(source)) out.push({ mode: "helper", text: source })

  return out
}

/** `[text.trim()]`, or `[]` when that is empty: one pass of trim-then-drop-empty. */
function nonEmptyTrimmed(text: string): string[] {
  const trimmed = text.trim()

  return trimmed !== "" ? [trimmed] : []
}

function sameValue(a: JsonValue | undefined, b: JsonValue | undefined): boolean {
  return a === b
}

interface EncodeValueInput {
  mode: ValueMode
  text: string
  previous: JsonValue | undefined
  typeOf?: (path: string) => string | null
}

/**
 * Write `text` in `mode`. `previous` keeps the stored form: a number or bool stored as text
 * stays text, a YAML literal stays a literal; an emptied field goes back to unset (Text mode
 * writes the empty string `''`, which is a value).
 */
export function encodeValue({
  mode,
  text,
  previous,
  typeOf,
}: EncodeValueInput): JsonValue | undefined {
  switch (mode) {
    case "text":
      return quoteString(text)
    case "template":
      return text === ""
        ? cleared(previous)
        : encodeTemplate({
            template: text,
            previous: typeof previous === "string" ? previous : null,
            typeOf,
          })
    case "list":
      return stringListLiteral(text.split("\n").flatMap(nonEmptyTrimmed))
    case "helper":
      return celValue(text, previous)
    case "unknown":
      return UNKNOWN_VALUE
    case "number": {
      const trimmed = text.trim()

      if (trimmed === "") return cleared(previous)

      if (!NUMBER_LITERAL.test(trimmed)) return trimmed

      return typeof previous === "string" ? trimmed : Number(trimmed)
    }

    case "bool": {
      const on = text.trim() === "true"

      return typeof previous === "string" ? String(on) : on
    }

    case "field":
      return text.trim() === "" ? cleared(previous) : text.trim()
    case "param":
      return text.trim() === "" ? cleared(previous) : `params.${text.trim()}`
    case "formula":
      return celValue(text, previous)
    default:
      return unreachable(mode)
  }
}

interface SwitchTextInput {
  state: ValueState
  stored: JsonValue | undefined
  to: ValueMode
}

/** The text a mode's input starts with when the author switches to it from `state`. */
export function switchText({ state, stored, to }: SwitchTextInput): string {
  if (to === state.mode) return state.text

  if (to === "formula") return textOf(stored)

  if (to === "template" && state.mode === "text") return state.text

  if (to === "bool") return "true"

  return ""
}

interface TypeFitsInput {
  found: string | null
  expected: string | null | undefined
}

/** Types the field picker treats as interchangeable (`int` fits a `decimal` input). */
export function typeFits({ found, expected }: TypeFitsInput): boolean {
  if (!expected || !found) return true

  const a = found.replace(/\s+/g, "")
  const b = expected.replace(/\s+/g, "")

  if (a === b) return true

  const numeric = new Set(["int", "decimal"])

  if (numeric.has(a) && numeric.has(b)) return true

  if (b.startsWith("enum[") && a === "string") return true

  if (a.startsWith("enum[") && b === "string") return true

  return false
}

/** The values of an `enum[A, B]` type, or null. */
export function enumValues(type: string | null | undefined): string[] | null {
  const match = /^enum\[(.*)\]$/.exec((type ?? "").trim())

  if (!match) return null

  return defined(match[1], "match[1]").split(",").flatMap(nonEmptyTrimmed)
}
