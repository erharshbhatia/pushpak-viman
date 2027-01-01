import { type ResponseCheck, type WireSchema, wireCheck } from "@/shared/api/wire-schema"
/**
 * The response checks of the builder client, by the answer type `client.ts` names. Most are a
 * generated component check (`schema-wire.ts`); the DTOs that loosen a component (a field made
 * optional in `dto.ts`) or have no component (lists, the JSON Schema answers) get their shape here.
 */

import type {
  Draft,
  GraphVersion,
  PreviewList,
  PreviewOptions,
  PreviewSession,
  PreviewStarted,
  PreviewTurn,
  Suggestion,
} from "./dto"
import type { PydanticSchema } from "./json-schema"
import type { components } from "./schema"
import { builderWire } from "./schema-wire"

type Schemas = components["schemas"]

/** A component's schema with some fields no longer required and some replaced. */
interface Loosening {
  optional?: readonly string[]
  properties?: { readonly [name: string]: WireSchema }
}

function loosen(name: keyof Schemas, change: Loosening): WireSchema {
  const base: WireSchema = builderWire[name]
  const optional = new Set(change.optional ?? [])

  return {
    ...base,
    properties: { ...base.properties, ...change.properties },
    required: (base.required ?? []).filter((field) => !optional.has(field)),
  }
}

/** The check of a builder answer against `schema`, whose `$ref`s name builder components. */
function builderCheck<T>(schema: WireSchema): ResponseCheck<T> {
  return wireCheck({ schema, defs: builderWire })
}

/** The check that a body is a list of the component `name`. */
export function isBuilderList<K extends keyof Schemas>(name: K): ResponseCheck<Schemas[K][]> {
  return builderCheck({ type: "array", items: { $ref: name } })
}

/** An empty answer (204 No Content), which the transport reads as null. */
export const isNoContent: ResponseCheck<null> = (value: unknown, problems?: string[]) => {
  if (value !== null) problems?.push("$ (expected no content)")

  return value === null
}

export const isStringList = builderCheck<string[]>({ type: "array", items: { type: "string" } })

const SCHEMA_LIST: WireSchema = { type: "array", items: { $ref: "PydanticSchema" } }
const SCHEMA_MAP: WireSchema = { type: "object", additionalProperties: { $ref: "PydanticSchema" } }

/** `PydanticSchema` (json-schema.ts) as a wire schema: an object whose known keywords are typed. */
const PYDANTIC_SCHEMA: WireSchema = {
  type: "object",
  properties: {
    type: { anyOf: [{ type: "string" }, { type: "array", items: { type: "string" } }] },
    properties: SCHEMA_MAP,
    required: { type: "array", items: { type: "string" } },
    items: { $ref: "PydanticSchema" },
    additionalProperties: { anyOf: [{ type: "boolean" }, { $ref: "PydanticSchema" }] },
    anyOf: SCHEMA_LIST,
    oneOf: SCHEMA_LIST,
    enum: { type: "array" },
    $ref: { type: "string" },
    $defs: SCHEMA_MAP,
    title: { type: "string" },
    description: { type: "string" },
    minimum: { type: "number" },
    maximum: { type: "number" },
    pattern: { type: "string" },
  },
}

/** A JSON Schema answer (`/catalog/node-types/{type}/schema`, `/catalog/graph-schema`). */
export const isPydanticSchema: ResponseCheck<PydanticSchema> = wireCheck({
  schema: PYDANTIC_SCHEMA,
  defs: { PydanticSchema: PYDANTIC_SCHEMA },
})

// `dto.ts` types the JSON fields of these (spec, layout, scenarios, scenario) as JSON, which is
// what their components' JsonObject and JsonValue schemas check.
export const isDraft = builderCheck<Draft>(builderWire.DraftOut)
export const isGraphVersion = builderCheck<GraphVersion>(builderWire.GraphVersionOut)
export const isSuggestion = builderCheck<Suggestion>(builderWire.SuggestionOut)
export const isSuggestionList = builderCheck<Suggestion[]>({
  type: "array",
  items: builderWire.SuggestionOut,
})

/** `dto.ts` makes a session's `mode` optional. */
const PREVIEW_SESSION = loosen("PreviewSessionOut", { optional: ["mode"] })

export const isPreviewSession = builderCheck<PreviewSession>(PREVIEW_SESSION)

export const isPreviewOptions = builderCheck<PreviewOptions>(
  loosen("PreviewOptionsOut", {
    optional: ["connected_configured", "connected_channels", "connected_tools"],
  }),
)

export const isPreviewList = builderCheck<PreviewList>(
  loosen("PreviewListOut", { properties: { items: { type: "array", items: PREVIEW_SESSION } } }),
)

export const isPreviewStarted = builderCheck<PreviewStarted>(
  loosen("PreviewStartedOut", { properties: { session: PREVIEW_SESSION } }),
)

export const isPreviewTurn = builderCheck<PreviewTurn>(
  loosen("PreviewTurnOut", { properties: { session: PREVIEW_SESSION } }),
)
