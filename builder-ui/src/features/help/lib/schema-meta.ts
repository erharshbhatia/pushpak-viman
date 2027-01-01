/**
 * What the engine's JSON Schemas say about a field the guide documents: required, default,
 * options, bounds, the schema's own description. A node field is found by its dotted name
 * (`calls.tool` descends through the map of calls; `extra_options.id` through the list), a
 * section field by its `$defs` entry. Pure.
 */

import { fieldInfo, type FieldInfo } from "@/entities/flow"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import { defined } from "@/shared/lib/defined"

interface DerefInput {
  schema: PydanticSchema
  node: PydanticSchema | undefined
}

function deref({ schema, node }: DerefInput): PydanticSchema | undefined {
  let current = node

  for (let depth = 0; current?.$ref && depth < 16; depth++)
    current = schema.$defs?.[current.$ref.split("/").pop() ?? ""]

  const options = current?.anyOf ?? current?.oneOf

  if (!options) return current

  const real = options.filter((s) => s.type !== "null")

  return real.length === 1 ? deref({ schema, node: real[0] }) : current
}

/** The object schema whose `properties` hold the last name of `names`, or undefined. */
function ownerOf(schema: PydanticSchema, names: readonly string[]): PydanticSchema | undefined {
  let owner = deref({ schema, node: schema })

  for (const name of names.slice(0, -1)) {
    const prop = deref({ schema, node: owner?.properties?.[name] })

    if (!prop) return undefined

    if (prop.properties) owner = prop
    else if (prop.additionalProperties && typeof prop.additionalProperties === "object")
      owner = deref({ schema, node: prop.additionalProperties })
    else if (prop.items) owner = deref({ schema, node: prop.items })
    else return undefined
  }

  return owner
}

/** Whether the schema has a field at `names` (a node type's config, dotted for nested). */
export function hasSchemaField(
  schema: PydanticSchema | undefined,
  names: readonly string[],
): boolean {
  const last = names.at(-1)

  if (!schema || last === undefined) return false

  const owner = ownerOf(schema, names)

  return Boolean(owner?.properties && last in owner.properties)
}

/** The schema details of a node field (dotted `names`), or null when the schema lacks it. */
export function nodeFieldMeta(
  schema: PydanticSchema | undefined,
  names: readonly string[],
): FieldInfo | null {
  if (!schema || !hasSchemaField(schema, names)) return null

  const owner = defined(ownerOf(schema, names), "ownerOf(schema, names)")

  return fieldInfo({ ...owner, $defs: schema.$defs ?? {} }, [
    defined(names[names.length - 1], "names[names.length - 1]"),
  ])
}

interface SectionFieldMetaInput {
  schema: PydanticSchema | undefined
  def: string
  field: string
}

/** The schema details of `field` of the `$defs` entry `def`, or null when there is none. */
export function sectionFieldMeta({ schema, def, field }: SectionFieldMetaInput): FieldInfo | null {
  const owner = schema?.$defs?.[def]

  if (!schema || !owner?.properties || !(field in owner.properties)) return null

  return fieldInfo({ ...owner, $defs: schema.$defs ?? {} }, [field])
}

/** The item definition of a graph-document section (`context` → `ContextSlotSpec`). */
export function sectionItemDef(
  schema: PydanticSchema | undefined,
  section: string,
): string | undefined {
  const node = schema?.properties?.[section]

  if (!schema || !node) return undefined

  const refOf = (n: PydanticSchema | undefined): string | undefined => {
    if (!n) return undefined

    if (n.$ref) return n.$ref.split("/").pop()

    const inner =
      n.additionalProperties && typeof n.additionalProperties === "object"
        ? n.additionalProperties
        : n.items

    if (inner) return refOf(inner)

    const real = (n.anyOf ?? n.oneOf)?.filter((s) => s.type !== "null")

    return real && real.length === 1 ? refOf(real[0]) : undefined
  }

  return refOf(node)
}
