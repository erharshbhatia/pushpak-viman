/**
 * A node type's Pydantic JSON Schema (`GET /catalog/node-types/{type}/schema`) → a form: a
 * field plan the document converter encodes and decodes by, plus a JSON-Forms schema and
 * uischema in the narrow subset the SDK's properties panel renders (primitives, no `$ref`,
 * no `anyOf`, no maps, no `integer`). What does not fit is edited as JSON text (`json`) or as
 * a literal-or-expression string (`cel`); the plan records which, so the round trip is
 * lossless. Per-node-type editors replace these generic forms.
 */
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import type { JsonObject } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

/** The control a node field is edited with. */
type FieldKind = "text" | "longtext" | "number" | "boolean" | "enum" | "cel" | "json"

/** One field of a node form: its name, control and options. */
export interface FieldPlan {
  name: string
  kind: FieldKind
  required: boolean
  options?: string[]
}

/** A node type's form: its fields and the JSON-Forms schemas drawn from them. */
export interface NodeForm {
  fields: FieldPlan[]
  /** JSON-Forms data schema (the SDK's `NodeSchema` subset). */
  schema: JsonObject
  /** JSON-Forms uischema using the SDK's control types. */
  uischema: JsonObject
}

/** Drawn by the canvas (handles and edges), not edited in the form. */
const CANVAS_FIELDS = new Set(["type", "edges"])
/** `description` is the SDK's shared property: shown on the node and in the panel header.
 * `title` is the node's display name, carried by the document converter. */
const SHARED_FIELDS = new Set(["description", "title"])
const LONG_TEXT = new Set(["message", "goal", "summary", "customer_message"])

/** The form for a node type, from its Pydantic JSON Schema. */
export function nodeForm(source: PydanticSchema): NodeForm {
  const defs = source.$defs ?? {}
  const required = new Set(source.required ?? [])
  const fields: FieldPlan[] = []

  for (const [name, property] of Object.entries(source.properties ?? {})) {
    if (CANVAS_FIELDS.has(name) || SHARED_FIELDS.has(name)) continue

    fields.push({ name, required: required.has(name), ...classify({ property, defs, name }) })
  }

  return { fields, schema: formSchema(fields), uischema: formUiSchema(fields) }
}

interface ClassifyInput {
  property: PydanticSchema
  defs: Record<string, PydanticSchema>
  name: string
}

/** The control a schema property is edited with (and its options for an enum). */
export function classify({
  property,
  defs,
  name,
}: ClassifyInput): Pick<FieldPlan, "kind" | "options"> {
  const nonNull = variants(property, defs).filter((s) => s.type !== "null")
  const only = nonNull.length === 1 ? nonNull[0] : undefined

  if (only) {
    if (only.enum) return { kind: "enum", options: only.enum.map(String) }

    switch (only.type) {
      case "string":
        return { kind: LONG_TEXT.has(name) ? "longtext" : "text" }
      case "integer":
      case "number":
        return { kind: "number" }
      case "boolean":
        return { kind: "boolean" }
      case undefined:
      default:
        return { kind: "json" }
    }
  }

  // A union of primitives including string: a CEL expression or a literal (guards, values,
  // durations). Edited as text; non-string literals are re-parsed on save.
  const primitive = nonNull.every((s) =>
    ["string", "integer", "number", "boolean"].includes(String(s.type)),
  )

  if (primitive && nonNull.some((s) => s.type === "string")) return { kind: "cel" }

  return { kind: "json" }
}

/** The alternatives of a schema, `$ref`s resolved and nested `anyOf`/`oneOf` flattened. */
function variants(schema: PydanticSchema, defs: Record<string, PydanticSchema>): PydanticSchema[] {
  const resolved = resolve(schema, defs)
  const alternatives = resolved.anyOf ?? resolved.oneOf

  return alternatives ? alternatives.flatMap((s) => variants(s, defs)) : [resolved]
}

function resolve(schema: PydanticSchema, defs: Record<string, PydanticSchema>): PydanticSchema {
  let current = schema

  for (let depth = 0; current.$ref && depth < 16; depth++) {
    const name = current.$ref.split("/").pop() ?? ""

    current = defs[name] ?? {}
  }

  return current
}

function formSchema(fields: FieldPlan[]): JsonObject {
  const properties: JsonObject = { label: { type: "string" }, description: { type: "string" } }

  for (const field of fields) properties[field.name] = fieldSchema(field)

  return {
    type: "object",
    properties,
    required: ["label", ...fields.flatMap((f) => (f.required ? [f.name] : []))],
  }
}

function fieldSchema(field: FieldPlan): JsonObject {
  switch (field.kind) {
    case "number":
      return { type: "number" }
    case "boolean":
      return { type: "boolean" }
    case "enum":
      return { type: "string", options: options(field) }
    case "text":
    case "longtext":
    case "cel":
    case "json":
      return { type: "string" }
    default:
      return unreachable(field.kind)
  }
}

function options(field: FieldPlan): JsonObject[] {
  return (field.options ?? []).map((value) => ({ label: value, value }))
}

function scope(name: string): string {
  return `#/properties/${name}`
}

function formUiSchema(fields: FieldPlan[]): JsonObject {
  const controls: JsonObject[] = [
    { type: "Text", scope: scope("label"), label: "Node id (renames apply to new nodes only)" },
    { type: "TextArea", scope: scope("description"), label: "description", minRows: 1, maxRows: 4 },
  ]

  for (const field of fields) {
    const label = `${field.name}${hint(field.kind)}`

    switch (field.kind) {
      case "boolean":
        controls.push({ type: "Switch", scope: scope(field.name), label })
        break
      case "enum":
        controls.push({ type: "Select", scope: scope(field.name), label, options: options(field) })
        break
      case "json":
      case "longtext":
        controls.push({
          type: "TextArea",
          scope: scope(field.name),
          label,
          minRows: 2,
          maxRows: 14,
        })
        break
      case "text":
      case "number":
      case "cel":
        controls.push({ type: "Text", scope: scope(field.name), label })
        break
      default:
        unreachable(field.kind)
    }
  }

  return {
    type: "VerticalLayout",
    elements: [{ type: "Accordion", label: "Node config", elements: controls }],
  }
}

function hint(kind: FieldKind): string {
  if (kind === "json") return " (JSON)"

  if (kind === "cel") return " (CEL or literal)"

  return ""
}
