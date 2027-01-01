/**
 * Graph document (graph-format.md §2, §6) ⇄ canvas model
 * (src/entities/flow/model/canvas-node.ts).
 *
 * - One canvas node per `nodes` entry; canvas node id = node id; `data.type` = node type.
 * - A node's display `title` is `data.properties.title`; `displayName` prefers it
 *   to the id. A new node whose typed name cannot be its id keeps that name as its title.
 * - Node config lives in `data.properties`, encoded per the type's field plan (schema-form.ts).
 *   Values that do not fit their field's kind ride along untouched in `_extra`, so an unedited
 *   load → save is lossless.
 * - One canvas edge per edge target: a plain `label: target` is one edge; a guarded list
 *   `label: [{when, to}, ...]` is one edge per entry, in order, with the entry's other keys kept.
 *   The source handle id is the edge label.
 * - Every non-node section (graph, intents, params, context, responses, ...) is copied from the
 *   loaded document unchanged.
 * - Canvas positions go to the draft's `layout` (not part of the checksum). Each node's name
 *   (`node-title.ts`) rides in the canvas properties as `title` and is saved as the node's
 *   `title` in the spec; a name an older draft kept in `layout.nodes[id].title` is still read.
 * - Ids are never asked for: a new node's id comes from its name, its message, or
 *   `<type>_<n>`; the entry is the first node placed unless the author picked another.
 */

import { asObject, parseJson, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import {
  TARGET_HANDLE,
  type CanvasEdge,
  type CanvasNode,
  type EdgeMeta,
  type NodeProperties,
  type Point,
} from "./canvas-node"
import type { Forms } from "./catalog"
import { isMachineId, nodeIdFromName, slugify } from "./ids"
import { isPlaceholderName } from "./name-words"
import { TITLE_PROPERTY, titleOf } from "./node-title"
import type { FieldPlan } from "./schema-form"
import { specNodes } from "./spec"

/** The `format` a stored layout must have to be read. */
export const LAYOUT_FORMAT = "workflowbuilder-sdk/1"
/** The direction the stored layout runs in. */
export const LAYOUT_DIRECTION = "DOWN"
const GUARD_PREVIEW = 22

/** A document as the canvas draws it. */
export interface CanvasState {
  nodes: CanvasNode[]
  edges: CanvasEdge[]
  /** Node ids that had no stored position (to auto-layout). */
  unplaced: string[]
}

export { entryOf } from "./entry"

interface DocumentToCanvasInput {
  spec: JsonObject
  layout: JsonObject | null
  forms: Forms
}

/** A graph document and its stored layout → canvas nodes and edges. */
export function documentToCanvas({ spec, layout, forms }: DocumentToCanvasInput): CanvasState {
  const positions = storedPositions(layout)
  const nodes: CanvasNode[] = []
  const edges: CanvasEdge[] = []
  const unplaced: string[] = []

  for (const { id, type, exits, stored: node } of specNodes(spec)) {
    const position = positions[id]

    if (!position) unplaced.push(id)

    const title = titleOf({ spec, layout, id })
    const config = title !== null ? { ...node, [TITLE_PROPERTY]: title } : node

    nodes.push({
      id,
      type,
      position: position ?? { x: 0, y: 0 },
      data: { type, properties: encode({ id, node: config, plan: forms[type] ?? [] }) },
    })

    for (const { label: edgeLabel, target } of exits) {
      if (target.form === "single") {
        // The source handle names the label; the edge itself stays unlabelled.
        edges.push(
          edge({
            source: id,
            target: target.to,
            meta: { label: "", edgeLabel, form: "single" },
            index: 0,
          }),
        )
      } else {
        target.entries.forEach(({ to, when, stored }, index) => {
          const { to: _to, ...entry } = stored

          edges.push(
            edge({
              source: id,
              target: to,
              meta: { label: guardText(edgeLabel, when), edgeLabel, form: "list", entry },
              index,
            }),
          )
        })
      }
    }
  }

  return { nodes, edges, unplaced }
}

/** What a guarded edge shows: its (shortened) `when`, or "(else)" for the fallback entry. */
export function guardText(edgeLabel: string, when: JsonValue | undefined): string {
  const prefix = edgeLabel === "next" ? "" : `${edgeLabel}: `

  if (typeof when !== "string") return `${edgeLabel === "next" ? "" : `${edgeLabel} `}(else)`

  const guard = when.length > GUARD_PREVIEW ? `${when.slice(0, GUARD_PREVIEW - 2)}…` : when

  return `${prefix}${guard}`
}

interface EdgeIdInput {
  source: string
  edgeLabel: string
  index: number
}

/** The canvas id of an edge: its source, label and place in a guarded list. */
export function edgeId({ source, edgeLabel, index }: EdgeIdInput): string {
  return `${source}--${edgeLabel}--${index}`
}

interface EdgeInput {
  source: string
  target: string
  meta: EdgeMeta
  index: number
}

function edge({ source, target, meta, index }: EdgeInput): CanvasEdge {
  return {
    id: edgeId({ source, edgeLabel: meta.edgeLabel, index }),
    source,
    target,
    sourceHandle: meta.edgeLabel,
    targetHandle: TARGET_HANDLE,
    data: meta,
  }
}

const NOT_ENCODABLE = Symbol("not-encodable")

type Encoded = { value: unknown; literal?: boolean } | typeof NOT_ENCODABLE

interface NodePropertiesOfInput {
  id: string
  config: JsonObject
  plan: readonly FieldPlan[]
}

/**
 * A node's config (every key but `type` and `edges`) → its canvas properties. `nodeConfigOf`
 * is the inverse; per-node-type editors (`pages/draft/ui/editors`) read and write through the pair, so what
 * they write is exactly what a save stores.
 */
export function nodePropertiesOf({ id, config, plan }: NodePropertiesOfInput): NodeProperties {
  return encode({ id, node: config, plan })
}

/** A node's canvas properties → its config (no `type`/`edges`), and fields that do not decode. */
export function nodeConfigOf(
  properties: NodeProperties,
  plan: readonly FieldPlan[],
): { config: JsonObject; problems: string[] } {
  const problems: string[] = []
  // Kept-as-is values first, so a field edited in the form (often stored as `null`, e.g.
  // `guard`, `timeout`, `description`) wins over the value it was loaded with.
  const { _extra: kept, _literal: literalFields } = properties
  const config: JsonObject = { ...kept }

  if (typeof properties.description === "string" && properties.description !== "") {
    config.description = properties.description
  }

  const title = properties[TITLE_PROPERTY]

  if (typeof title === "string" && title.trim() !== "") config[TITLE_PROPERTY] = title.trim()

  const literal = new Set(literalFields ?? [])

  for (const field of plan) {
    const decoded = decodeValue({
      field,
      value: properties[field.name],
      wasLiteral: literal.has(field.name),
    })

    if (decoded.problem) problems.push(`${field.name}: ${decoded.problem}`)
    else if (decoded.value !== undefined) config[field.name] = decoded.value
  }

  return { config, problems }
}

interface EncodeInput {
  id: string
  node: JsonObject
  plan: readonly FieldPlan[]
}

function encode({ id, node, plan }: EncodeInput): NodeProperties {
  const properties: NodeProperties = { label: id }
  const extra: JsonObject = {}
  const literal: string[] = []
  const planned = new Map(plan.map((field) => [field.name, field]))

  for (const [key, value] of Object.entries(node)) {
    if (key === "type" || key === "edges") continue

    if (key === "description" && typeof value === "string") {
      properties.description = value
      continue
    }

    if (key === TITLE_PROPERTY && typeof value === "string") {
      properties[TITLE_PROPERTY] = value
      continue
    }

    const field = planned.get(key)
    const encoded = field ? encodeValue(field, value) : NOT_ENCODABLE

    if (encoded === NOT_ENCODABLE) {
      extra[key] = value
    } else {
      properties[key] = encoded.value

      if (encoded.literal) literal.push(key)
    }
  }

  if (Object.keys(extra).length > 0) Object.assign(properties, { _extra: extra })

  if (literal.length > 0) Object.assign(properties, { _literal: literal })

  return properties
}

function encodeValue(field: FieldPlan, value: JsonValue): Encoded {
  if (value === null) return NOT_ENCODABLE

  switch (field.kind) {
    case "json":
      return { value: JSON.stringify(value, null, 2) }
    case "number":
      return typeof value === "number" ? { value } : NOT_ENCODABLE
    case "boolean":
      return typeof value === "boolean" ? { value } : NOT_ENCODABLE
    case "cel":
      if (typeof value === "string") return { value }

      return typeof value === "object"
        ? NOT_ENCODABLE
        : { value: JSON.stringify(value), literal: true }
    case "text":
    case "longtext":
    case "enum":
      return typeof value === "string" ? { value } : NOT_ENCODABLE
    default:
      return unreachable(field.kind)
  }
}

/** What a save writes, and why it cannot yet. */
export interface SaveResult {
  spec: JsonObject
  layout: JsonObject
  /** Fields that could not be decoded (`node.field: reason`); nothing is saved while any exist. */
  problems: string[]
}

/** The minimum of a canvas node the save path reads (SDK nodes satisfy it too). */
type SavedNode = Pick<CanvasNode, "id" | "position"> & {
  data: { type: string; properties: NodeProperties }
}

/** The canvas ids → document ids of a save, and the names typed for new nodes. */
interface AssignedIds {
  ids: Map<string, string>
  /** Canvas id → the author's name, for new nodes whose label is a name rather than an id. */
  titles: Map<string, string>
}

interface AssignIdsInput {
  nodes: readonly SavedNode[]
  baseNodes: JsonObject
  responses?: JsonObject
}

/**
 * Ids for a save, never asked of the author: a known node keeps its
 * id; a new node's id comes from, in order, its label when that already is a free id, its name
 * (the label or `title` the author typed: "Check the customer ID" → `check_the_customer_id`,
 * kept as its name), the first words of its message, or `<type>_<n>`. Every id is unique, so a
 * dropped node is never invalid.
 */
export function assignIds({ nodes, baseNodes, responses = {} }: AssignIdsInput): AssignedIds {
  const ids = new Map<string, string>()
  const titles = new Map<string, string>()
  const taken = new Set<string>()

  for (const node of nodes) {
    if (node.id in baseNodes) {
      ids.set(node.id, node.id)
      taken.add(node.id)
    }
  }

  for (const node of nodes) {
    if (ids.has(node.id)) continue

    const properties = node.data.properties
    // The palette fills a new node's label with its kind ("Offer a list to choose from"): that is
    // a placeholder, not a name, so it neither names the node nor makes its id.
    const rawLabel = textProperty(properties.label)
    const label = !isMachineId(rawLabel) && isPlaceholderName(rawLabel) ? "" : rawLabel
    const typed = textProperty(properties[TITLE_PROPERTY])
    const name = (isPlaceholderName(typed) ? "" : typed) || label
    const fallback = node.data.type.toLowerCase()
    let id = ""

    if (label && isMachineId(label) && !taken.has(label) && (!name || name === label)) id = label
    else if (name && slugify(name)) id = nodeIdFromName({ name, taken, fallback })
    else {
      const said = slugify(messageText(properties, responses), 24)

      if (said) id = nodeIdFromName({ name: said, taken, fallback })
    }

    for (let n = 1; !id; n++) {
      const candidate = `${fallback}_${n}`

      if (!taken.has(candidate)) id = candidate
    }

    if (name && name !== id && !isMachineId(name)) titles.set(node.id, name)

    ids.set(node.id, id)
    taken.add(id)
  }

  return { ids, titles }
}

function textProperty(value: unknown): string {
  return typeof value === "string" ? value.trim() : ""
}

/** The first wording of the response a node says (`message`, else `prompt`), if the document has it. */
function messageText(properties: NodeProperties, responses: JsonObject): string {
  for (const key of ["message", "prompt"]) {
    const ref = properties[key]

    if (typeof ref !== "string" || !(ref in responses)) continue

    const text = firstText(asObject(responses[ref]).text)

    if (text) return text.replace(/\{\{.*?\}\}|\{%.*?%\}/g, " ")
  }

  return ""
}

function firstText(value: JsonValue | undefined): string {
  if (typeof value === "string") return value

  for (const inner of Object.values(asObject(value))) {
    const found = firstText(inner)

    if (found) return found
  }

  return ""
}

interface DecodeValueInput {
  field: FieldPlan
  value: unknown
  wasLiteral: boolean
}

function decodeValue({ field, value, wasLiteral }: DecodeValueInput): {
  value?: JsonValue
  problem?: string
} {
  if (value === undefined || value === null || value === "") return {}

  switch (field.kind) {
    case "json":
      try {
        return { value: parseJson(textOf(value)) }
      } catch {
        return { problem: "not valid JSON" }
      }

    case "number":
    case "boolean":
      // The form's number and yes/no controls hold only what `encodeValue` loaded into them (a
      // number or a boolean) or what they write (the same kinds).
      if (typeof value === "number" || typeof value === "boolean") return { value }

      return { problem: field.kind === "number" ? "not a number" : "not yes or no" }
    case "cel":
      if (wasLiteral) {
        try {
          const parsed = parseJson(textOf(value))

          if (typeof parsed !== "object") return { value: parsed }
        } catch {
          // edited into an expression: keep the text
        }
      }

      return { value: textOf(value) }
    case "text":
    case "longtext":
    case "enum":
      return { value: textOf(value) }
    default:
      return unreachable(field.kind)
  }
}

/** Form values are text; anything else is shown as JSON rather than "[object Object]". */
function textOf(value: unknown): string {
  if (typeof value === "string") return value

  if (typeof value === "number" || typeof value === "boolean") return String(value)

  return JSON.stringify(value) ?? ""
}

function storedPositions(layout: JsonObject | null): Record<string, Point> {
  if (!layout || layout.format !== LAYOUT_FORMAT) return {}

  const out: Record<string, Point> = {}

  for (const [id, raw] of Object.entries(asObject(layout.nodes))) {
    const p = asObject(raw)

    if (typeof p.x === "number" && typeof p.y === "number") out[id] = { x: p.x, y: p.y }
  }

  return out
}

/** Node id named by a diagnostic's `yaml_path` (`nodes.<id>...`), if any. */
export function nodeIdOfPath(yamlPath: string): string | null {
  const match = /^nodes\.([^.[\]]+)/.exec(yamlPath)

  return match?.[1] ?? null
}
