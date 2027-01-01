/**
 * "Text with fields": a value joined from text and fields, written as a template —
 * `Customer: {{ctx.name}}` — instead of `'Customer: ' + ctx.name`. A field that is not text is
 * wrapped in `string()`; `{{ctx.x or unknown}}` writes `(has(ctx.x) ? ctx.x : 'unknown')`, the
 * fallback shown when the field is missing. `readTemplate` reads a stored join back into the
 * template only when writing it again gives the identical text (lossless). Pure: no React.
 */

import { FIELD_PATH, quoteString, parseCel, unparen, type Expr } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

/** One piece of a template: literal text, or a field (wrapped in `string()`, with a fallback). */
export type TemplatePart =
  | { kind: "text"; text: string }
  | { kind: "field"; path: string; wrap: boolean; fallback: string | null }

const PLACEHOLDER = /\{\{\s*([A-Za-z_][A-Za-z0-9_.]*)(?:\s+or\s+([^{}]*?))?\s*\}\}/g

interface TemplatePartsInput {
  template: string
  wrapped: ReadonlySet<string>
  typeOf?: (path: string) => string | null
}

/** The parts of a template text; `wrapped` are the fields to write in `string()` (when `typeOf` can't tell). */
export function templateParts({ template, wrapped, typeOf }: TemplatePartsInput): TemplatePart[] {
  const parts: TemplatePart[] = []
  let last = 0

  for (const match of template.matchAll(PLACEHOLDER)) {
    const before = template.slice(last, match.index)

    if (before) parts.push({ kind: "text", text: before })

    const path = defined(match[1], "match[1]")
    const type = typeOf?.(path) ?? null
    const notText = type !== null && type !== "string" && !type.startsWith("enum[")

    parts.push({
      kind: "field",
      path,
      wrap: wrapped.has(path) || notText,
      fallback: match[2] ?? null,
    })
    last = (match.index ?? 0) + match[0].length
  }

  const after = template.slice(last)

  if (after) parts.push({ kind: "text", text: after })

  return parts
}

function printPart(part: TemplatePart): string {
  if (part.kind === "text") return quoteString(part.text)

  const value = part.wrap ? `string(${part.path})` : part.path

  return part.fallback === null
    ? value
    : `(has(${part.path}) ? ${value} : ${quoteString(part.fallback)})`
}

/** CEL text of the parts (`''` for no parts). */
export function printTemplate(parts: readonly TemplatePart[]): string {
  return parts.length === 0 ? "''" : parts.map(printPart).join(" + ")
}

/** The fields written in `string()` in a stored join, so editing keeps them wrapped. */
export function wrappedFields(source: string | null | undefined): Set<string> {
  const parts = source ? partsOf(source) : null

  return new Set((parts ?? []).flatMap((p) => (p.kind === "field" && p.wrap ? [p.path] : [])))
}

/** The field one `{{…}}` of a template names (`{{ctx.name or 'you'}}` → `ctx.name`), or null. */
export function fieldOf(source: string): string | null {
  return [...source.matchAll(PLACEHOLDER)][0]?.[1] ?? null
}

interface EncodeTemplateInput {
  template: string
  previous?: string | null
  typeOf?: (path: string) => string | null
}

/** Write a template as CEL (`previous`: the stored value, whose `string()` wraps are kept). */
export function encodeTemplate({ template, previous, typeOf }: EncodeTemplateInput): string {
  return printTemplate(templateParts({ template, wrapped: wrappedFields(previous), typeOf }))
}

function fieldPart(e: Expr): TemplatePart | null {
  if (e.e === "path" && FIELD_PATH.test(e.path))
    return { kind: "field", path: e.path, wrap: false, fallback: null }

  if (e.e === "call" && e.name === "string" && e.args.length === 1) {
    const arg = defined(e.args[0], "e.args[0]")

    if (arg.e === "path" && FIELD_PATH.test(arg.path))
      return { kind: "field", path: arg.path, wrap: true, fallback: null }
  }

  return null
}

function partOf(e: Expr): TemplatePart | null {
  if (e.e === "literal")
    return e.literal.kind === "string" ? { kind: "text", text: e.literal.value } : null

  const field = fieldPart(e)

  if (field) return field

  if (e.e !== "paren") return null

  const x = unparen(e)

  if (x.e !== "cond" || x.else.e !== "literal" || x.else.literal.kind !== "string") return null

  const value = fieldPart(x.then)
  const test = x.test

  if (!value || value.kind !== "field") return null

  if (test.e !== "call" || test.name !== "has" || test.args.length !== 1) return null

  const arg = defined(test.args[0], "test.args[0]")

  if (arg.e !== "path" || arg.path !== value.path) return null

  return { ...value, fallback: x.else.literal.value }
}

function partsOf(source: string): TemplatePart[] | null {
  const parsed = parseCel(source)

  if (!parsed.ok || parsed.expr.e !== "add") return null

  const parts: TemplatePart[] = []

  for (const item of parsed.expr.items) {
    const part = partOf(item)

    if (!part) return null

    parts.push(part)
  }

  return parts
}

function partText(part: TemplatePart): string {
  if (part.kind === "text") return part.text

  return part.fallback === null ? `{{${part.path}}}` : `{{${part.path} or ${part.fallback}}}`
}

/**
 * The template a stored join reads as (`'Customer: ' + ctx.name` → `Customer: {{ctx.name}}`),
 * or null: not a join of text and fields, no text in it, two texts in a row, braces in the
 * text, or a spelling that would not be written back identically.
 */
export function readTemplate(source: string): string | null {
  const parts = partsOf(source)

  if (!parts || !parts.some((p) => p.kind === "text") || !parts.some((p) => p.kind === "field"))
    return null

  for (let i = 0; i < parts.length; i++) {
    const part = defined(parts[i], "parts[i]")

    if (part.kind === "text" && (/[{}]/.test(part.text) || parts[i - 1]?.kind === "text"))
      return null

    if (
      part.kind === "field" &&
      part.fallback !== null &&
      (/[{}]/.test(part.fallback) || part.fallback !== part.fallback.trim() || part.fallback === "")
    )
      return null
  }

  const template = parts.map(partText).join("")

  return encodeTemplate({ template, previous: source }) === source ? template : null
}
