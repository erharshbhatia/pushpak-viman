/**
 * Help read from the graph document's JSON Schema (`GET /catalog/graph-schema`): a section's
 * or a field's description, its enum options, its pattern, whether it is required. The schema
 * is Pydantic's (`$defs` + `$ref` + `anyOf` for optionals); it is read loosely. Pure.
 */
import { plainHelp } from "@/pages/draft/model/catalog/plain"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"

/** What the schema says about one field, for its label, hint and checks. */
export interface FieldHelp {
  title?: string
  description?: string
  options?: string[]
  pattern?: string
  required: boolean
}

interface DerefInput {
  schema: PydanticSchema
  node: PydanticSchema | undefined
  depth?: number
}

function deref({ schema, node, depth = 0 }: DerefInput): PydanticSchema | undefined {
  if (!node || depth > 8) return node

  if (node.$ref) {
    const name = node.$ref.replace("#/$defs/", "")
    const target = schema.$defs?.[name]

    return target
      ? deref({
          schema,
          node: { ...target, description: node.description ?? target.description },
          depth: depth + 1,
        })
      : node
  }

  const options = node.anyOf ?? node.oneOf

  if (options) {
    const nonNull = options.filter((o) => o.type !== "null")

    if (nonNull.length === 1)
      return deref({
        schema,
        node: { ...nonNull[0], description: node.description ?? nonNull[0]?.description },
        depth: depth + 1,
      })
  }

  return node
}

/** The definition `$defs[name]`. */
export function definition(
  schema: PydanticSchema | undefined,
  name: string,
): PydanticSchema | undefined {
  return schema?.$defs?.[name]
}

interface FieldHelpInput {
  schema: PydanticSchema | undefined
  owner: PydanticSchema | undefined
  field: string
}

/** Help for `field` of the object schema `owner` (a `$defs` entry or a section schema). */
export function fieldHelp({ schema, owner, field }: FieldHelpInput): FieldHelp {
  if (!schema || !owner) return { required: false }

  const node = deref({ schema, node: owner.properties?.[field] })
  const help: FieldHelp = { required: (owner.required ?? []).includes(field) }

  if (!node) return help

  if (node.title) help.title = node.title

  if (node.description) help.description = plainHelp(node.description)

  if (node.enum) help.options = node.enum.filter((v): v is string => typeof v === "string")

  // `pattern` is not in PydanticSchema: read it only when the node has it.
  const pattern = "pattern" in node ? node.pattern : undefined

  if (typeof pattern === "string") help.pattern = pattern

  return help
}

interface EnumOptionsInput {
  schema: PydanticSchema | undefined
  name: string
  fallback?: string[]
}

/** The string enum of `$defs[name]` (e.g. `FactSource`, `ResponseMode`), or `fallback`. */
export function enumOptions({ schema, name, fallback = [] }: EnumOptionsInput): string[] {
  const values = definition(schema, name)?.enum
  const options = values?.filter((v): v is string => typeof v === "string")

  return options && options.length > 0 ? options : fallback
}
