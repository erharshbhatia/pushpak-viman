/**
 * Type expressions (graph-format §3) as the type builder edits them: a
 * base type (a primitive, a named `ns.Type` or `local.Type`, or `enum` with its values) and an
 * optional "list of". `parseTypeExpr` reads the text the document stores; `printTypeExpr`
 * writes the same syntax back (`enum[A, B]`, `list<T>`), so a type the builder can show
 * round-trips unchanged. Shapes it cannot show (`map<…>`, nested lists) parse to null and the
 * builder falls back to plain text. Pure: no React.
 */

/** The engine's primitive types (engine/graph/types.py `PRIMITIVES`). */
export const PRIMITIVE_TYPES = [
  "string",
  "int",
  "decimal",
  "bool",
  "date",
  "datetime",
  "duration",
] as const

/** The base the builder shows for `enum[...]`. */
export const ENUM_BASE = "enum"

/** A type expression in parts: its base, its values and whether it is a list. */
export interface TypeModel {
  /** A primitive, `ns.Type`, `local.Type`, or `enum` (then `enumValues` holds the values). */
  base: string
  list: boolean
  enumValues: string[]
}

const NAMED = /^[a-z][a-z0-9_]*\.[A-Za-z][A-Za-z0-9_]*$/
const ENUM_VALUE = /^[A-Za-z0-9_]+$/

const PRIMITIVES: readonly string[] = PRIMITIVE_TYPES

function parseBase(text: string): Omit<TypeModel, "list"> | null {
  if (PRIMITIVES.includes(text) || NAMED.test(text)) return { base: text, enumValues: [] }

  if (text.startsWith("enum[") && text.endsWith("]")) {
    const inner = text.slice(5, -1).trim()
    const values = inner === "" ? [] : inner.split(",").map((v) => v.trim())

    if (!values.every((v) => ENUM_VALUE.test(v))) return null

    return { base: ENUM_BASE, enumValues: values }
  }

  return null
}

/** The builder's model of `text`, or null when the builder cannot show it (edit as text). */
export function parseTypeExpr(text: string): TypeModel | null {
  const trimmed = text.trim()

  if (trimmed === "") return { base: "", list: false, enumValues: [] }

  if (trimmed.startsWith("list<") && trimmed.endsWith(">")) {
    const inner = parseBase(trimmed.slice(5, -1).trim())

    return inner ? { ...inner, list: true } : null
  }

  const base = parseBase(trimmed)

  return base ? { ...base, list: false } : null
}

/** The type expression for `model`, in the engine's syntax (`list<enum[A, B]>`). */
export function printTypeExpr(model: TypeModel): string {
  if (model.base === "") return ""

  const base = model.base === ENUM_BASE ? `enum[${model.enumValues.join(", ")}]` : model.base

  return model.list ? `list<${base}>` : base
}

/** Whether `value` may be an enum value (`[A-Za-z0-9_]+`, as the engine parses them). */
export function isEnumValue(value: string): boolean {
  return ENUM_VALUE.test(value)
}

/** The element type of `list<T>`, else null. */
export function listItemType(type: string | null): string | null {
  if (!type) return null

  const match = /^list<(.+)>$/.exec(type.trim())

  return match?.[1]?.trim() ?? null
}
