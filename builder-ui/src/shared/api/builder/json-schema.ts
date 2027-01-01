/**
 * The JSON Schema the builder API sends for a node type, a graph section or a type
 * (`/catalog/node-types/{type}/schema` and friends), as Pydantic emits it.
 */
import type { JsonValue } from "@/shared/lib/json"

/** A JSON Schema as Pydantic emits it (`$defs`, `$ref`, `anyOf`, ...); read loosely. */
export interface PydanticSchema {
  type?: string | string[]
  properties?: Record<string, PydanticSchema>
  required?: string[]
  items?: PydanticSchema
  additionalProperties?: boolean | PydanticSchema
  anyOf?: PydanticSchema[]
  oneOf?: PydanticSchema[]
  enum?: JsonValue[]
  const?: JsonValue
  $ref?: string
  $defs?: Record<string, PydanticSchema>
  title?: string
  description?: string
  default?: JsonValue
  minimum?: number
  maximum?: number
  pattern?: string
}
