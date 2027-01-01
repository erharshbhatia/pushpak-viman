/**
 * Inline create, in pure functions: naming a new response after its node, adding a
 * response, a context slot or a local type to the document, inferring a new slot's type and
 * source from the node that saves into it, and the subgraph helpers (auto-map inputs, outputs
 * to slots, interface input → context slot + copy). Nothing here names a tenant or workflow;
 * types come from the catalog and the document.
 */
import {
  dataScope,
  type NamedTypeFields,
  slugOf,
  entryOf,
  hasNode,
  specNode,
  specContext,
} from "@/entities/flow"
import type { JsonPath } from "@/entities/flow"
import type { EventSourceOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
import { asObject, canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { listItemType } from "../../types/type-expr"
import { payloadType } from "../waits/derive"

/** Fact sources of a context slot (graph-format §4, `FactSource`). */
export type FactSource = "ENTERPRISE" | "CUSTOMER" | "MODEL" | "COMPUTED"

const SOURCE_BY_TYPE = {
  ACT: "ENTERPRISE",
  FETCH: "ENTERPRISE",
  WAIT_EVENT: "ENTERPRISE",
  COLLECT: "CUSTOMER",
  CHOOSE: "CUSTOMER",
  CONFIRM: "CUSTOMER",
  EXTRACT: "MODEL",
  AGENT: "MODEL",
  SET: "COMPUTED",
  DECIDE: "COMPUTED",
  SUBGRAPH: "COMPUTED",
} satisfies Record<string, FactSource>

/** The fact source of a slot saved by a node of this type. */
export function slotSourceFor(nodeType: string): FactSource {
  return lookup(SOURCE_BY_TYPE, nodeType) ?? "COMPUTED"
}

/** A fresh response: a template with one English default text. */
export function newResponse(text = ""): JsonObject {
  return {
    mode: "TEMPLATE",
    text: { en: { default: text } },
    evidence: [],
    fallback: null,
    instructions: null,
  }
}

interface NewResponseIdInput {
  nodeId: string
  path: JsonPath
  taken: Iterable<string>
}

/**
 * The id of a new response for `nodeId`'s field at `path`: the node id for its main message
 * (`message`), else `<node>_<field>` (`ask_amount_prompt`); `_2`, `_3`… when taken. A node
 * not named yet may still carry its type's title as its canvas id ("Offer a list to choose from"):
 * the id is always a machine id, never built from display text (V030).
 */
export function newResponseId({ nodeId, path, taken }: NewResponseIdInput): string {
  const used = new Set(taken)
  const field = path.toReversed().find((p): p is string => typeof p === "string") ?? "message"
  const node = machineId({ text: nodeId, fallback: "message" })
  const base = field === "message" ? node : `${node}_${field}`

  if (!used.has(base)) return base

  for (let n = 2; ; n++) if (!used.has(`${base}_${n}`)) return `${base}_${n}`
}

interface MachineIdInput {
  text: string
  fallback: string
}

/** `text` as a machine id (`^[a-z][a-z0-9_]*$`): kept when it already is one, else its slug. */
export function machineId({ text, fallback }: MachineIdInput): string {
  return /^[a-z][a-z0-9_]*$/.test(text) ? text : slugOf({ name: text, fallback })
}

interface WithResponseInput {
  spec: JsonObject
  id: string
  response?: JsonObject
}

/** The document with `responses[id]` added (or replaced). */
export function withResponse({
  spec,
  id,
  response = newResponse(),
}: WithResponseInput): JsonObject {
  return { ...spec, responses: { ...asObject(spec.responses), [id]: response } }
}

/** `order_status` → `OrderStatus` (a local type named after its slot). */
export function pascalCase(name: string): string {
  return name
    .split(/[^A-Za-z0-9]+/)
    .flatMap((part) => (part ? [defined(part[0], "part[0]").toUpperCase() + part.slice(1)] : []))
    .join("")
}

/** A field spec map (`{name: {type, required}}`) from catalog fields. */
export function fieldSpecs(
  fields: readonly { name: string; type: string; required?: boolean }[],
): JsonObject {
  return Object.fromEntries(
    fields.map((f) => [f.name, { type: f.type, required: f.required !== false }]),
  )
}

/** What a new slot is declared as: its type, source, and any local type it needs. */
export interface SlotProposal {
  slot: string
  type: string
  source: FactSource
  /** Where the type came from, for the button ("from the tool's output"). */
  from: string | null
  /** Local types to declare with it (`types.<Name>.fields`). */
  newTypes: Record<string, JsonObject>
  /** Personal data (a mobile number, an email, a name): masked in logs and traces. */
  pii?: boolean
}

/** The parts of the catalog slot inference reads: tools, flows, types and sources. */
export interface InferenceCatalog {
  tools: readonly { name: string; output: string | null }[]
  subgraphs: readonly {
    ref: string
    outputs: readonly { name: string; type: string; required: boolean }[]
  }[]
  types: readonly NamedTypeFields[]
  /** Event sources (WAIT_EVENT saves the update: the source's payload type). */
  eventSources?: readonly EventSourceOut[]
}

interface LocalTypeForInput {
  spec: JsonObject
  slot: string
  fields: JsonObject
}

/**
 * A local type with `fields` for slot `slot`: an existing local type with exactly those fields
 * is reused; else a new one named after the slot (`local.OrderStatus`, `2`… when taken).
 */
function localTypeFor({ spec, slot, fields }: LocalTypeForInput): {
  type: string
  newTypes: Record<string, JsonObject>
} {
  const types = asObject(spec.types)
  const wanted = canonical(fields)

  for (const [name, raw] of Object.entries(types)) {
    if (canonical(asObject(raw).fields) === wanted) return { type: `local.${name}`, newTypes: {} }
  }

  const base = pascalCase(slot) || "Value"
  let name = base

  for (let n = 2; name in types; n++) name = `${base}${n}`

  return { type: `local.${name}`, newTypes: { [name]: { fields } } }
}

interface ExpressionTypeInput {
  expression: JsonValue | undefined
  spec: JsonObject
  types: readonly NamedTypeFields[]
}

/** The type of a CEL value when it is a literal or a plain path of the data scope. */
function expressionType({ expression, spec, types }: ExpressionTypeInput): string | null {
  if (typeof expression === "number") return Number.isInteger(expression) ? "int" : "decimal"

  if (typeof expression === "boolean") return "bool"

  if (typeof expression !== "string") return null

  const text = expression.trim()

  if (/^'[^']*'$/.test(text) || /^"[^"]*"$/.test(text)) return "string"

  if (/^-?\d+$/.test(text)) return "int"

  if (/^-?\d+\.\d+$/.test(text)) return "decimal"

  if (text === "true" || text === "false") return "bool"

  const found = dataScope({ spec, namedTypes: types }).find((entry) => entry.path === text)

  return found?.type ?? null
}

/** The node, its config and the object holding its save target. */
export interface SlotContext {
  nodeType: string
  /** The node's config. */
  config: JsonObject
  /** The object holding the save target (a FETCH call; the config itself otherwise). */
  scope: JsonObject
  /** For SET: the value expression of this key. */
  value?: JsonValue
  spec: JsonObject
  catalog: InferenceCatalog
}

interface PlainInput {
  type: string | null
  from: string | null
}

/** Type and source of a new slot `slot`, inferred from the node that saves into it. */
export function inferSlot(slot: string, context: SlotContext): SlotProposal {
  const { nodeType, config, scope, spec, catalog } = context
  const source = slotSourceFor(nodeType)
  const plain = ({ type, from }: PlainInput): SlotProposal => ({
    slot,
    type: type ?? "string",
    source,
    from: type ? from : null,
    newTypes: {},
  })
  const local = (fields: JsonObject, from: string): SlotProposal => ({
    slot,
    source,
    from,
    ...localTypeFor({ spec, slot, fields }),
  })

  switch (nodeType) {
    case "ACT":
    case "FETCH": {
      const tool = catalog.tools.find(
        (t) => t.name === (nodeType === "ACT" ? config.tool : scope.tool),
      )

      return plain({ type: tool?.output ?? null, from: tool ? `the output of ${tool.name}` : null })
    }

    case "SUBGRAPH": {
      const sub = catalog.subgraphs.find((s) => s.ref === config.graph)

      if (!sub || sub.outputs.length === 0) return plain({ type: null, from: null })

      return local(fieldSpecs(sub.outputs), `the outputs of ${sub.ref}`)
    }

    case "EXTRACT":
      return plain({
        type: typeof config.schema === "string" && config.schema ? config.schema : null,
        from: "the schema",
      })
    case "AGENT": {
      const output = asObject(config.output)

      return Object.keys(output).length > 0
        ? local(output, "the output fields")
        : plain({ type: null, from: null })
    }

    case "DECIDE": {
      const policyId = typeof config.policy === "string" ? config.policy : ""
      const output = asObject(asObject(asObject(spec.policies)[policyId]).output)

      return Object.keys(output).length > 0
        ? local(output, `the outputs of policy ${policyId}`)
        : plain({ type: null, from: null })
    }

    case "COLLECT": {
      const type = asObject(config.slot).type

      return plain({ type: typeof type === "string" && type ? type : null, from: "the slot type" })
    }

    case "CHOOSE": {
      const choices = Array.isArray(config.choices)
        ? config.choices.filter((c): c is string => typeof c === "string")
        : []

      if (choices.length > 0) {
        const enumerable = choices.every((c) => /^[A-Za-z0-9_]+$/.test(c))

        return plain({
          type: enumerable ? `enum[${choices.join(", ")}]` : "string",
          from: "the choices",
        })
      }

      const item = listItemType(
        expressionType({ expression: config.options, spec, types: catalog.types }),
      )

      return plain({ type: item, from: "the option type" })
    }

    case "CONFIRM":
      return plain({ type: "bool", from: "a yes/no answer" })
    case "WAIT_EVENT": {
      const eventSource = catalog.eventSources?.find((s) => s.name === config.source)
      const type = payloadType(eventSource, catalog.types)

      return plain({ type, from: eventSource ? `the updates of ${eventSource.name}` : null })
    }

    case "SET":
      return plain({
        type: expressionType({ expression: context.value, spec, types: catalog.types }),
        from: "the value",
      })
    default:
      return plain({ type: null, from: null })
  }
}

/** The document with slot `proposal` declared in `context` (and its local types in `types`). */
export function withSlot(spec: JsonObject, proposal: SlotProposal): JsonObject {
  const out: JsonObject = {
    ...spec,
    context: {
      ...asObject(spec.context),
      [proposal.slot]: {
        type: proposal.type,
        source: proposal.source,
        freshness: null,
        pii: proposal.pii === true,
      },
    },
  }

  if (Object.keys(proposal.newTypes).length > 0)
    out.types = { ...asObject(spec.types), ...proposal.newTypes }

  return out
}

/** The slot a `ctx.<slot>[.field…]` path saves into, or null. */
export function slotOfPath(path: string): string | null {
  const match = /^ctx\.([a-z_][a-zA-Z0-9_]*)/.exec(path.trim())

  return match?.[1] ?? null
}

interface AutoMapInputsInput {
  input: JsonObject
  inputs: readonly { name: string }[]
  spec: JsonObject
}

/** Subgraph inputs mapped to same-named declared slots (`x` → `ctx.x`), keeping set ones. */
export function autoMapInputs({ input, inputs, spec }: AutoMapInputsInput): JsonObject {
  const context = specContext(spec)
  const out: JsonObject = { ...input }

  for (const { name } of inputs) {
    const current = out[name]

    if ((current === undefined || current === "") && name in context) out[name] = `ctx.${name}`
  }

  return out
}

/** Subgraph outputs with no declared slot of the same name (for `save_as: ctx`). */
export function missingOutputSlots(
  outputs: readonly { name: string; type: string }[],
  spec: JsonObject,
): { name: string; type: string }[] {
  const context = specContext(spec)

  return outputs.filter((o) => !(o.name in context))
}

/** The document with one COMPUTED slot per missing subgraph output (each output its own slot). */
export function withOutputSlots(
  spec: JsonObject,
  outputs: readonly { name: string; type: string }[],
): JsonObject {
  let out = spec

  for (const o of missingOutputSlots(outputs, spec)) {
    out = withSlot(out, {
      slot: o.name,
      type: o.type,
      source: "COMPUTED",
      from: null,
      newTypes: {},
    })
  }

  return out
}

/**
 * An interface input made usable as `ctx.<name>`: a context slot of the input's type and
 * a copy `ctx.<name>: input.<name>` at the start. The copy goes into the entry node when it is a
 * SET; otherwise a SET node `copy_inputs` is added before the entry and becomes the entry.
 */
export function withInputCopied(spec: JsonObject, name: string): JsonObject {
  const inputs = asObject(asObject(spec.interface).inputs)
  const type = asObject(inputs[name]).type
  let out = spec

  if (!(name in specContext(spec))) {
    out = withSlot(out, {
      slot: name,
      type: typeof type === "string" && type ? type : "string",
      source: "COMPUTED",
      from: null,
      newTypes: {},
    })
  }

  const entry = entryOf(out)
  const start = entry ? (specNode(out, entry)?.stored ?? {}) : null
  const copy = { [`ctx.${name}`]: `input.${name}` }

  if (entry && start?.type === "SET") {
    const set = asObject(start.set)

    if (`ctx.${name}` in set) return out

    return {
      ...out,
      nodes: { ...asObject(out.nodes), [entry]: { ...start, set: { ...set, ...copy } } },
    }
  }

  let id = "copy_inputs"

  for (let n = 2; hasNode(out, id); n++) id = `copy_inputs_${n}`

  const node: JsonObject = {
    type: "SET",
    description: "Copy the interface inputs into context",
    set: copy,
    edges: entry ? { next: entry } : {},
  }

  return { ...out, entry: id, nodes: { [id]: node, ...asObject(out.nodes) } }
}

/** Inputs of the interface not yet copied into a context slot. */
export function uncopiedInputs(spec: JsonObject): string[] {
  const context = specContext(spec)

  return Object.keys(asObject(asObject(spec.interface).inputs)).filter((name) => !(name in context))
}
