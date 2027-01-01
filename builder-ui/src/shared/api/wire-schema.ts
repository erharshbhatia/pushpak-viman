import { isObject } from "@/shared/lib/guards"
/**
 * Response checks for the engine-api clients (builder and chat). `npm run gen:api` and
 * `scripts/gen-chat-api.mjs` write each OpenAPI component as a `WireSchema` next to its
 * `schema.d.ts`; `wireMismatch` checks a parsed body against one before the client types it.
 *
 * A check is as tolerant as the generated type: extra fields pass, a field is required where
 * openapi-typescript makes it required (listed in `required`, or given a `default`), and the
 * string, number and length limits the types do not carry are not checked.
 */
import type { JsonValue } from "@/shared/lib/json"

export type WireType = "string" | "number" | "integer" | "boolean" | "null" | "object" | "array"

/** The part of a JSON Schema that the generated TypeScript types encode. */
export interface WireSchema {
  type?: WireType | readonly WireType[]
  properties?: { readonly [name: string]: WireSchema }
  /** Fields the type makes required: OpenAPI's `required` plus every field with a `default`. */
  required?: readonly string[]
  items?: WireSchema
  /** The value schema of a map; absent when any value goes. */
  additionalProperties?: WireSchema
  anyOf?: readonly WireSchema[]
  enum?: readonly JsonValue[]
  const?: JsonValue
  /** The name of another component in the same `WireSchemas`. */
  $ref?: string
}

/** The components of one OpenAPI document, by name. */
export interface WireSchemas {
  readonly [name: string]: WireSchema
}

/**
 * Narrows a parsed body to the type `T` a client names for it. On a mismatch it adds the path
 * where the body broke the check to `problems`, for the error message.
 */
export type ResponseCheck<T> = (value: unknown, problems?: string[]) => value is T

/** What a wire check compares against: a schema and the components its `$ref`s name. */
export interface WireCheck {
  schema: WireSchema
  defs: WireSchemas
}

/**
 * The check that a body matches `schema`, typed as `T`. Only the generated component checks and
 * the DTO checks in `builder/checks.ts` call it, each with the type its schema was made from.
 */
export function wireCheck<T>(check: WireCheck): ResponseCheck<T> {
  return (value: unknown, problems?: string[]): value is T => {
    const found = wireMismatch(value, check)

    if (found !== null) problems?.push(found)

    return found === null
  }
}

/** Where `value` first breaks the check, as a path from the body (`$.items[2].id`), or null. */
export function wireMismatch(value: unknown, check: WireCheck): string | null {
  return mismatch(value, { ...check, path: "$" })
}

interface At extends WireCheck {
  path: string
}

function mismatch(value: unknown, at: At): string | null {
  const { schema, defs, path } = at

  if (schema.$ref !== undefined) {
    const target = defs[schema.$ref]

    if (!target) return `${path} (no schema named ${schema.$ref})`

    return mismatch(value, { ...at, schema: target })
  }

  if (schema.const !== undefined && !sameJson(value, schema.const)) return path

  if (schema.enum && !schema.enum.some((choice) => sameJson(value, choice))) return path

  if (schema.anyOf) {
    const matched = schema.anyOf.some(
      (option) => mismatch(value, { ...at, schema: option }) === null,
    )

    if (!matched) return path
  }

  if (schema.type !== undefined && !hasType(value, schema.type)) return path

  if (Array.isArray(value)) return arrayMismatch(value, at)

  if (isObject(value)) return objectMismatch(value, at)

  return null
}

function arrayMismatch(value: unknown[], at: At): string | null {
  const { items } = at.schema

  if (!items) return null

  for (const [index, item] of value.entries()) {
    const found = mismatch(item, { ...at, schema: items, path: `${at.path}[${index}]` })

    if (found !== null) return found
  }

  return null
}

function objectMismatch(value: Record<string, unknown>, at: At): string | null {
  const { schema, path } = at

  for (const name of schema.required ?? []) {
    if (!(name in value)) return `${path}.${name}`
  }

  const properties = schema.properties ?? {}

  for (const [name, field] of Object.entries(value)) {
    const fieldSchema = Object.hasOwn(properties, name)
      ? properties[name]
      : schema.additionalProperties

    if (!fieldSchema) continue

    const found = mismatch(field, { ...at, schema: fieldSchema, path: `${path}.${name}` })

    if (found !== null) return found
  }

  return null
}

/** What each JSON Schema type accepts. */
const TYPE_TESTS = {
  string: (value) => typeof value === "string",
  // openapi-typescript types both as `number`, so an integer field takes any number.
  number: (value) => typeof value === "number",
  integer: (value) => typeof value === "number",
  boolean: (value) => typeof value === "boolean",
  null: (value) => value === null,
  object: isObject,
  array: Array.isArray,
} satisfies Record<WireType, (value: unknown) => boolean>

function hasType(value: unknown, type: WireType | readonly WireType[]): boolean {
  if (typeof type !== "string") return type.some((one) => hasType(value, one))

  return TYPE_TESTS[type](value)
}

function sameJson(value: unknown, expected: JsonValue): boolean {
  if (expected === null || typeof expected !== "object") return value === expected

  return JSON.stringify(value) === JSON.stringify(expected)
}
