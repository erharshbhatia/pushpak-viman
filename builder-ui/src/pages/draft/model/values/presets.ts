/**
 * The presets library: common conditions and values a product manager would
 * otherwise write in CEL ("text is not empty", "length between A and B", "join text"). Each
 * preset names its blanks and builds the formula from them; the Presets menu next to a Formula
 * offers them, and the condition builder can offer the condition ones too. Pure.
 */
import { quoteString } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

/** A blank a preset asks the author to fill. */
export interface PresetBlank {
  name: string
  label: string
  /** `field`: a saved-field picker; `template`: text with `{{ctx.x}}` placeholders. */
  kind: "field" | "number" | "text" | "template"
  placeholder?: string
}

/** A common condition or value, with its blanks and the formula it builds. */
export interface Preset {
  id: string
  label: string
  /** A condition is true or false; a value computes something to save or send. */
  group: "condition" | "value"
  blanks: readonly PresetBlank[]
  /** `typeOf` gives a field's declared type (for `string()` around non-text values). */
  build: (
    args: Readonly<Record<string, string>>,
    typeOf?: (path: string) => string | null,
  ) => string
}

const FIELD: PresetBlank = { name: "field", label: "Field", kind: "field" }

interface NumInput {
  text: string | undefined
  fallback: string
}

const num = ({ text, fallback }: NumInput): string =>
  text !== undefined && /^-?\d+(\.\d+)?$/.test(text.trim()) ? text.trim() : fallback

/** Every preset, in the menu's order. */
export const PRESETS: readonly Preset[] = [
  {
    id: "text_not_empty",
    label: "Text is not empty",
    group: "condition",
    blanks: [FIELD],
    build: (a) => `has(${a.field}) && size(${a.field}) > 0`,
  },
  {
    id: "length_between",
    label: "Length between A and B",
    group: "condition",
    blanks: [
      FIELD,
      { name: "min", label: "At least", kind: "number", placeholder: "1" },
      { name: "max", label: "At most", kind: "number", placeholder: "100" },
    ],
    build: (a) =>
      `size(${a.field}) >= ${num({ text: a.min, fallback: "1" })} && size(${a.field}) <= ${num({ text: a.max, fallback: "100" })}`,
  },
  {
    id: "list_one",
    label: "List has exactly one item",
    group: "condition",
    blanks: [FIELD],
    build: (a) => `size(${a.field}) == 1`,
  },
  {
    id: "value_exists",
    label: "Value exists",
    group: "condition",
    blanks: [FIELD],
    build: (a) => `has(${a.field})`,
  },
  {
    id: "join_text",
    label: "Join text",
    group: "value",
    blanks: [
      {
        name: "template",
        label: "Text",
        kind: "template",
        placeholder: "Customer reported: {{ctx.hazard}}",
      },
    ],
    build: (a, typeOf) => joinText(a.template ?? "", typeOf),
  },
  {
    id: "value_or_default",
    label: "Value, or a default when missing",
    group: "value",
    blanks: [FIELD, { name: "fallback", label: "Default text", kind: "text" }],
    build: (a) => `has(${a.field}) ? ${a.field} : ${quoteString(a.fallback ?? "")}`,
  },
  {
    id: "first_item",
    label: "First item of a list",
    group: "value",
    blanks: [FIELD],
    build: (a) => `${a.field}[0]`,
  },
]

export function presetById(id: string): Preset | undefined {
  return PRESETS.find((p) => p.id === id)
}

/**
 * `Customer reported: {{ctx.hazard}}` → `'Customer reported: ' + ctx.hazard`. A placeholder
 * whose declared type is known and not text is wrapped in `string()`.
 */
export function joinText(template: string, typeOf?: (path: string) => string | null): string {
  const parts: string[] = []
  let last = 0

  for (const match of template.matchAll(/\{\{\s*([^{}]+?)\s*\}\}/g)) {
    const before = template.slice(last, match.index)

    if (before) parts.push(quoteString(before))

    const path = defined(match[1], "match[1]")
    const type = typeOf?.(path) ?? null

    parts.push(
      type !== null && type !== "string" && !type.startsWith("enum[") ? `string(${path})` : path,
    )
    last = (match.index ?? 0) + match[0].length
  }

  const after = template.slice(last)

  if (after) parts.push(quoteString(after))

  return parts.length === 0 ? "''" : parts.join(" + ")
}
