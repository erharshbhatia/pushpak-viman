/**
 * Checked readers for the catalog fixtures (`catalog.json`, `editor-catalog.json`,
 * `editor-catalog.json`): each part is read into the builder API's own type and throws
 * naming the field that has the wrong shape.
 */
import type { EditorCatalog } from "@/entities/flow/api/editor-catalog"
import type { NodeTypeInfo, SubgraphInfo } from "@/entities/flow/model/catalog"
import type {
  EnumsOut,
  EventSourceOut,
  FunctionOut,
  NamedTypeOut,
  SubgraphOut,
  TeamOut,
  ToolOut,
} from "@/shared/api/builder/dto"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import { listAt, numberAt, objectAt, objectsAt, textAt } from "./json"

type FieldOut = ToolOut["inputs"][number]
type CallbackOut = NonNullable<ToolOut["callbacks"]>[number]
type EventStatusOut = NonNullable<EventSourceOut["statuses"]>[number]

const OP_CLASSES = ["READ", "WRITE_IDEMPOTENT", "WRITE_RECONCILABLE", "WRITE_UNSAFE"] as const
const READINESS = ["READY", "ASSUMED", "UNAVAILABLE"] as const
const EVENT_KINDS = ["AUTHORITATIVE", "HINT"] as const

function flagAt(value: JsonValue | undefined, what: string): boolean {
  if (typeof value !== "boolean") throw new TypeError(`${what} is not a boolean`)

  return value
}

function textsAt(value: JsonValue | undefined, what: string): string[] {
  return listAt(value, what).map((item, i) => textAt(item, `${what}[${i}]`))
}

/** Text or null; `undefined` when the field is absent. */
function maybeTextAt(value: JsonValue | undefined, what: string): string | null | undefined {
  return value === undefined || value === null ? value : textAt(value, what)
}

function labelsAt(value: JsonValue | undefined, what: string): Record<string, string> {
  return Object.fromEntries(
    Object.entries(objectAt(value, what)).map(([k, v]) => [k, textAt(v, `${what}.${k}`)]),
  )
}

function oneOfAt<const T extends string>(
  choices: readonly T[],
  value: JsonValue | undefined,
  what: string,
): T {
  if (!isOneOf(choices, value)) throw new TypeError(`${what} is not one of ${choices.join(", ")}`)

  return value
}

/** A node type as `GET /catalog/node-types` lists it. */
export function nodeTypeAt(value: JsonValue, what = "node type"): NodeTypeInfo {
  const o = objectAt(value, what)

  return {
    type: textAt(o.type, `${what}.type`),
    group: textAt(o.group, `${what}.group`),
    traits: textsAt(o.traits, `${what}.traits`),
    required_edges: textsAt(o.required_edges, `${what}.required_edges`),
    optional_edges: textsAt(o.optional_edges, `${what}.optional_edges`),
    optional_edge_prefixes: textsAt(o.optional_edge_prefixes, `${what}.optional_edge_prefixes`),
    any_label: flagAt(o.any_label, `${what}.any_label`),
    common_edges: textsAt(o.common_edges, `${what}.common_edges`),
    runnable: flagAt(o.runnable, `${what}.runnable`),
  }
}

function schemaMapAt(value: JsonValue | undefined, what: string): Record<string, PydanticSchema> {
  return Object.fromEntries(
    Object.entries(objectAt(value, what)).map(([k, v]) => [k, schemaAt(v, `${what}.${k}`)]),
  )
}

/**
 * A JSON Schema as Pydantic emits it. The keys PydanticSchema names are checked; the others
 * (`pattern`, `format`, ...) stay as they are, as the code reading the schema expects.
 */
export function schemaAt(value: JsonValue | undefined, what = "schema"): PydanticSchema {
  const {
    type,
    properties,
    required,
    items,
    additionalProperties,
    anyOf,
    oneOf,
    enum: choices,
    const: constant,
    $ref,
    $defs,
    title,
    description,
    default: fallback,
    ...rest
  }: JsonObject = objectAt(value, what)
  const out: PydanticSchema = { ...rest }

  if (type !== undefined) out.type = typeof type === "string" ? type : textsAt(type, `${what}.type`)

  if (properties !== undefined) out.properties = schemaMapAt(properties, `${what}.properties`)

  if (required !== undefined) out.required = textsAt(required, `${what}.required`)

  if (items !== undefined) out.items = schemaAt(items, `${what}.items`)

  if (additionalProperties !== undefined)
    out.additionalProperties =
      typeof additionalProperties === "boolean"
        ? additionalProperties
        : schemaAt(additionalProperties, `${what}.additionalProperties`)

  if (anyOf !== undefined)
    out.anyOf = listAt(anyOf, `${what}.anyOf`).map((s, i) => schemaAt(s, `${what}.anyOf[${i}]`))

  if (oneOf !== undefined)
    out.oneOf = listAt(oneOf, `${what}.oneOf`).map((s, i) => schemaAt(s, `${what}.oneOf[${i}]`))

  if (choices !== undefined) out.enum = listAt(choices, `${what}.enum`)

  if (constant !== undefined) out.const = constant

  if ($ref !== undefined) out.$ref = textAt($ref, `${what}.$ref`)

  if ($defs !== undefined) out.$defs = schemaMapAt($defs, `${what}.$defs`)

  if (title !== undefined) out.title = textAt(title, `${what}.title`)

  if (description !== undefined) out.description = textAt(description, `${what}.description`)

  if (fallback !== undefined) out.default = fallback

  return out
}

/** Node type → its raw JSON Schema. */
export function schemasAt(
  value: JsonValue | undefined,
  what = "schemas",
): Record<string, PydanticSchema> {
  return schemaMapAt(value, what)
}

/** A published subgraph as the canvas catalog keeps it. */
export function subgraphInfoAt(value: JsonValue, what = "subgraph"): SubgraphInfo {
  const o = objectAt(value, what)

  return {
    ref: textAt(o.ref, `${what}.ref`),
    graph_id: textAt(o.graph_id, `${what}.graph_id`),
    version: numberAt(o.version, `${what}.version`),
    title: textAt(o.title, `${what}.title`),
    outcomes: textsAt(o.outcomes, `${what}.outcomes`),
  }
}

function fieldAt(value: JsonValue, what: string): FieldOut {
  const o = objectAt(value, what)
  const field: FieldOut = {
    name: textAt(o.name, `${what}.name`),
    type: textAt(o.type, `${what}.type`),
    required: flagAt(o.required, `${what}.required`),
  }
  const title = maybeTextAt(o.title, `${what}.title`)
  const description = maybeTextAt(o.description, `${what}.description`)

  if (title !== undefined) field.title = title

  if (description !== undefined) field.description = description

  if (o.enum_labels !== undefined)
    field.enum_labels = labelsAt(o.enum_labels, `${what}.enum_labels`)

  return field
}

function fieldsAt(value: JsonValue | undefined, what: string): FieldOut[] {
  return listAt(value, what).map((f, i) => fieldAt(f, `${what}[${i}]`))
}

function callbackAt(value: JsonValue, what: string): CallbackOut {
  const o = objectAt(value, what)
  const callback: CallbackOut = {
    source: textAt(o.source, `${what}.source`),
    reference: textAt(o.reference, `${what}.reference`),
  }
  const title = maybeTextAt(o.title, `${what}.title`)

  if (title !== undefined) callback.title = title

  return callback
}

/** A tool as `GET /catalog/tools` lists it. */
export function toolAt(value: JsonValue, what = "tool"): ToolOut {
  const o = objectAt(value, what)
  const tool: ToolOut = {
    name: textAt(o.name, `${what}.name`),
    package: textAt(o.package, `${what}.package`),
    op_class: oneOfAt(OP_CLASSES, o.op_class, `${what}.op_class`),
    inputs: fieldsAt(o.inputs, `${what}.inputs`),
    output: o.output === null ? null : textAt(o.output, `${what}.output`),
    readiness: Object.fromEntries(
      Object.entries(objectAt(o.readiness, `${what}.readiness`)).map(([env, r]) => [
        env,
        oneOfAt(READINESS, r, `${what}.readiness.${env}`),
      ]),
    ),
  }
  const title = maybeTextAt(o.title, `${what}.title`)
  const description = maybeTextAt(o.description, `${what}.description`)
  const group = maybeTextAt(o.group, `${what}.group`)

  if (o.business_errors !== undefined)
    tool.business_errors = textsAt(o.business_errors, `${what}.business_errors`)

  if (title !== undefined) tool.title = title

  if (description !== undefined) tool.description = description

  if (group !== undefined) tool.group = group

  if (o.identity_inputs !== undefined)
    tool.identity_inputs = textsAt(o.identity_inputs, `${what}.identity_inputs`)

  if (o.business_error_labels !== undefined)
    tool.business_error_labels = labelsAt(o.business_error_labels, `${what}.business_error_labels`)

  if (o.callbacks !== undefined)
    tool.callbacks = listAt(o.callbacks, `${what}.callbacks`).map((c, i) =>
      callbackAt(c, `${what}.callbacks[${i}]`),
    )

  return tool
}

/** A named type as `GET /catalog/types` lists it. */
export function namedTypeAt(value: JsonValue, what = "type"): NamedTypeOut {
  const o = objectAt(value, what)

  return {
    name: textAt(o.name, `${what}.name`),
    namespace: textAt(o.namespace, `${what}.namespace`),
    fields: fieldsAt(o.fields, `${what}.fields`),
  }
}

function eventStatusAt(value: JsonValue, what: string): EventStatusOut {
  const o = objectAt(value, what)

  return {
    value: textAt(o.value, `${what}.value`),
    label: o.label === null ? null : textAt(o.label, `${what}.label`),
  }
}

/** An event source as `GET /catalog/event-sources` lists it. */
export function eventSourceAt(value: JsonValue, what = "event source"): EventSourceOut {
  const o = objectAt(value, what)
  const source: EventSourceOut = {
    name: textAt(o.name, `${what}.name`),
    kind: oneOfAt(EVENT_KINDS, o.kind, `${what}.kind`),
    correlation_source: textAt(o.correlation_source, `${what}.correlation_source`),
    payload_model:
      o.payload_model === null ? null : textAt(o.payload_model, `${what}.payload_model`),
    payload_fields: textsAt(o.payload_fields, `${what}.payload_fields`),
  }
  const title = maybeTextAt(o.title, `${what}.title`)
  const payloadType = maybeTextAt(o.payload_type, `${what}.payload_type`)
  const statusField = maybeTextAt(o.status_field, `${what}.status_field`)

  if (title !== undefined) source.title = title

  if (payloadType !== undefined) source.payload_type = payloadType

  if (statusField !== undefined) source.status_field = statusField

  if (o.statuses !== undefined)
    source.statuses = listAt(o.statuses, `${what}.statuses`).map((s, i) =>
      eventStatusAt(s, `${what}.statuses[${i}]`),
    )

  return source
}

function subgraphAt(value: JsonValue, what: string): SubgraphOut {
  const o = objectAt(value, what)

  return {
    ...subgraphInfoAt(o, what),
    description: o.description === null ? null : textAt(o.description, `${what}.description`),
    inputs: fieldsAt(o.inputs, `${what}.inputs`),
    outputs: fieldsAt(o.outputs, `${what}.outputs`),
  }
}

function teamAt(value: JsonValue, what: string): TeamOut {
  const o = objectAt(value, what)
  const team: TeamOut = {
    name: textAt(o.name, `${what}.name`),
    title: textAt(o.title, `${what}.title`),
  }

  if (o.reasons !== undefined) team.reasons = textsAt(o.reasons, `${what}.reasons`)

  return team
}

function functionAt(value: JsonValue, what: string): FunctionOut {
  const o = objectAt(value, what)

  return {
    name: textAt(o.name, `${what}.name`),
    arity: numberAt(o.arity, `${what}.arity`),
    namespace: o.namespace === null ? null : textAt(o.namespace, `${what}.namespace`),
    may_return_unknown: flagAt(o.may_return_unknown, `${what}.may_return_unknown`),
    doc: textAt(o.doc, `${what}.doc`),
  }
}

function enumsAt(value: JsonValue | undefined, what: string): EnumsOut {
  const o = objectAt(value, what)

  return {
    fact_sources: textsAt(o.fact_sources, `${what}.fact_sources`),
    freshness_classes: textsAt(o.freshness_classes, `${what}.freshness_classes`),
    target_environments: textsAt(o.target_environments, `${what}.target_environments`),
    graph_kinds: textsAt(o.graph_kinds, `${what}.graph_kinds`),
    op_classes: textsAt(o.op_classes, `${what}.op_classes`),
  }
}

/** The tools, types and event sources a catalog file lists (`editor-catalog.json`). */
export interface LiveCatalog {
  tools: ToolOut[]
  types: NamedTypeOut[]
  eventSources: EventSourceOut[]
}

/** The editor catalog parts besides node types and schemas. */
export type EditorCatalogParts = Omit<EditorCatalog, "nodeTypes" | "schemas">

/** `catalog.json` as `build:fixtures` writes it. */
export interface CatalogFile {
  nodeTypes: NodeTypeInfo[]
  schemas: Record<string, PydanticSchema>
  subgraphs: SubgraphInfo[]
}

export function liveCatalogAt(value: JsonValue, what = "live catalog"): LiveCatalog {
  const o = objectAt(value, what)

  return {
    tools: objectsAt(o.tools, `${what}.tools`).map((t, i) => toolAt(t, `${what}.tools[${i}]`)),
    types: objectsAt(o.types, `${what}.types`).map((t, i) => namedTypeAt(t, `${what}.types[${i}]`)),
    eventSources: objectsAt(o.eventSources, `${what}.eventSources`).map((s, i) =>
      eventSourceAt(s, `${what}.eventSources[${i}]`),
    ),
  }
}

/** The editor catalog parts besides node types and schemas (`editor-catalog.json`). */
export function editorCatalogPartsAt(
  value: JsonValue,
  what = "editor catalog",
): EditorCatalogParts {
  const o = objectAt(value, what)

  return {
    ...liveCatalogAt(o, what),
    subgraphs: listAt(o.subgraphs, `${what}.subgraphs`).map((s, i) =>
      subgraphAt(s, `${what}.subgraphs[${i}]`),
    ),
    teams: listAt(o.teams, `${what}.teams`).map((t, i) => teamAt(t, `${what}.teams[${i}]`)),
    enums: enumsAt(o.enums, `${what}.enums`),
    functions: listAt(o.functions, `${what}.functions`).map((f, i) =>
      functionAt(f, `${what}.functions[${i}]`),
    ),
  }
}

/** `catalog.json`: node types, their schemas and the published subgraphs. */
export function catalogFileAt(value: JsonValue, what = "catalog"): CatalogFile {
  const o = objectAt(value, what)

  return {
    nodeTypes: listAt(o.nodeTypes, `${what}.nodeTypes`).map((t, i) =>
      nodeTypeAt(t, `${what}.nodeTypes[${i}]`),
    ),
    schemas: schemasAt(o.schemas, `${what}.schemas`),
    subgraphs: listAt(o.subgraphs, `${what}.subgraphs`).map((s, i) =>
      subgraphInfoAt(s, `${what}.subgraphs[${i}]`),
    ),
  }
}
