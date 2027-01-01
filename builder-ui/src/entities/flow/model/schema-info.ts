/**
 * Field metadata from a node type's JSON Schema (`GET /catalog/node-types/{type}/schema`): for
 * a path inside the node config, whether it is required, its default, its allowed values,
 * bounds and description. Editors show these (required marks, defaults as placeholders, enum
 * options) so field rules come from the engine, not from the UI.
 */

import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import type { JsonValue } from "@/shared/lib/json"

import type { JsonPath } from "./json-path"

export interface FieldInfo {
  required: boolean
  default?: JsonValue
  options?: string[]
  minimum?: number
  maximum?: number
  description?: string
  /** The schema's own title (`Max Attempts`). */
  title?: string
}

/** Metadata for `path` (map keys and list indexes descend into `additionalProperties`/`items`). */
export function fieldInfo(schema: PydanticSchema | undefined, path: JsonPath): FieldInfo {
  if (!schema) return { required: false }

  const defs = schema.$defs ?? {}
  let current: PydanticSchema | undefined = schema
  let required = false

  for (const part of path) {
    const object = nonNull(current, defs)

    if (!object) return { required: false }

    if (typeof part === "number") {
      current = object.items
      required = false
    } else if (object.properties && part in object.properties) {
      required = (object.required ?? []).includes(part)
      current = object.properties[part]
    } else if (object.additionalProperties && typeof object.additionalProperties === "object") {
      current = object.additionalProperties
      required = false
    } else {
      return { required: false }
    }
  }

  const raw = current ?? {}
  const resolved = nonNull(raw, defs) ?? {}
  const info: FieldInfo = { required }
  const def = raw.default ?? resolved.default

  if (def !== undefined) info.default = def

  const values = resolved.enum ?? (resolved.items ? nonNull(resolved.items, defs)?.enum : undefined)

  if (values) info.options = values.map(String)

  const bounded = resolved

  if (typeof bounded.minimum === "number") info.minimum = bounded.minimum

  if (typeof bounded.maximum === "number") info.maximum = bounded.maximum

  const description = raw.description ?? resolved.description

  if (description) info.description = description

  const title = raw.title ?? resolved.title

  if (title) info.title = title

  return info
}

/** The single non-null alternative of a schema (refs resolved), or the schema itself. */
function nonNull(
  schema: PydanticSchema | undefined,
  defs: Record<string, PydanticSchema>,
): PydanticSchema | undefined {
  let current = schema

  for (let depth = 0; current?.$ref && depth < 16; depth++)
    current = defs[current.$ref.split("/").pop() ?? ""]

  if (!current) return undefined

  const options = current.anyOf ?? current.oneOf

  if (!options) return current

  const real = options.filter((s) => s.type !== "null")

  return real.length === 1 ? nonNull(real[0], defs) : current
}
