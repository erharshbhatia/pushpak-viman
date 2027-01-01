/**
 * Results saved by themselves: a node that saves
 * a result (a lookup, an action, an answer, a decision, an update it waited for) saves it into
 * a slot named after the node, declared silently with the type and source the node implies.
 * The author never names storage; an existing save target is kept. A slot only this node
 * fills follows the node when its type changes (another tool, other answers). Personal data
 * (mobile, email, name) is marked as such. Engine-generic. Pure.
 */

import { slugOf, uniqueId, specNodes, specSlot } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { inferSlot, slotOfPath, withSlot, type InferenceCatalog } from "../inline/model"

/** Node types that save their result into `save_as` (FETCH saves per call). */
export const SAVES_RESULT = new Set([
  "ACT",
  "CHOOSE",
  "COLLECT",
  "DECIDE",
  "WAIT_EVENT",
  "EXTRACT",
  "AGENT",
])

/** Slot names that hold personal data, by name. */
const PERSONAL =
  /(^|_)(mobile|phone|msisdn|email|e_mail|name|first_name|last_name|full_name|address)($|_)/

/** Whether a slot's name says it holds personal data. */
export function isPersonal(slot: string): boolean {
  return PERSONAL.test(slot)
}

export function slotsSavedByOthers(spec: JsonObject, nodeId: string): Set<string> {
  const out = new Set<string>()

  for (const { id, stored: node } of specNodes(spec)) {
    if (id === nodeId) continue

    const targets = [
      node.save_as,
      ...Object.values(asObject(node.calls)).map((c) => asObject(c).save_as),
    ]

    for (const target of targets) {
      const slot = typeof target === "string" ? slotOfPath(target) : null

      if (slot) out.add(slot)
    }
  }

  return out
}

interface AutoSlotNameInput {
  nodeId: string
  spec: JsonObject
  suffix?: string
  name?: string
}

/**
 * The slot node `nodeId` saves into when nothing is set: named after the step's typed `name`
 * (else its id), unique (a step renamed before it saved anything saves under its name).
 */
export function autoSlotName({
  nodeId,
  spec,
  suffix = "",
  name = nodeId,
}: AutoSlotNameInput): string {
  const named = name.trim() || nodeId
  const base = slugOf({ name: suffix ? `${named}_${suffix}` : named, fallback: "result" })

  return uniqueId(base, slotsSavedByOthers(spec, nodeId))
}

/** The name a node's automatic parts are made under: its typed `title`, else its id. */
function nameOf(nodeId: string, config: JsonObject): string {
  return typeof config.title === "string" && config.title.trim() !== "" ? config.title : nodeId
}

/** An edited node and what it takes to declare the slot it saves into. */
export interface AutoSaveInput {
  nodeId: string
  nodeType: string
  /** The node config after the author's edit. */
  config: JsonObject
  spec: JsonObject
  catalog: InferenceCatalog
  /** Update the slot's declared type when only this node fills it (the tool or answers changed). */
  refresh?: boolean
  /** Mark the slot as personal data whatever its name (a COLLECT preset for a mobile number). */
  personal?: boolean
}

interface WithSaveTargetInput {
  nodeId: string
  nodeType: string
  config: JsonObject
  spec: JsonObject
}

/**
 * The node config with its save target set when missing (SUBGRAPH: `ctx`; FETCH: per call,
 * `calls.<key>.save_as`).
 */
export function withSaveTarget({
  nodeId,
  nodeType,
  config,
  spec,
}: WithSaveTargetInput): JsonObject {
  if (nodeType === "FETCH") {
    const calls = asObject(config.calls)
    const keys = Object.keys(calls)
    let changed = false
    const next: JsonObject = {}

    for (const key of keys) {
      const call = asObject(calls[key])

      if (typeof call.save_as === "string" && call.save_as !== "") {
        next[key] = defined(calls[key], "calls[key]")
        continue
      }

      if (typeof call.tool !== "string" || call.tool === "") {
        next[key] = defined(calls[key], "calls[key]")
        continue
      }

      changed = true
      next[key] = {
        ...call,
        save_as: `ctx.${autoSlotName({ nodeId, spec, suffix: keys.length > 1 ? key : "", name: nameOf(nodeId, config) })}`,
      }
    }

    return changed ? { ...config, calls: next } : config
  }

  if (nodeType === "SUBGRAPH") {
    return typeof config.save_as === "string" && config.save_as !== ""
      ? config
      : { ...config, save_as: "ctx" }
  }

  if (!SAVES_RESULT.has(nodeType)) return config

  if (typeof config.save_as === "string" && config.save_as !== "") return config

  return {
    ...config,
    save_as: `ctx.${autoSlotName({ nodeId, spec, suffix: "", name: nameOf(nodeId, config) })}`,
  }
}

/**
 * The document with the slots this node saves into declared (type and source inferred, personal
 * data marked); with `refresh`, a slot only this node fills takes the newly inferred type.
 */
export function withSavedSlots(input: AutoSaveInput, spec: JsonObject): JsonObject {
  const { nodeId, nodeType, config, catalog } = input
  const scopes: { target: unknown; scope: JsonObject }[] =
    nodeType === "FETCH"
      ? Object.values(asObject(config.calls)).map((c) => ({
          target: asObject(c).save_as,
          scope: asObject(c),
        }))
      : [{ target: config.save_as, scope: config }]
  let out = spec
  const others = slotsSavedByOthers(spec, nodeId)

  for (const { target, scope } of scopes) {
    const slot = typeof target === "string" ? slotOfPath(target) : null

    if (!slot || typeof target !== "string" || target !== `ctx.${slot}`) continue

    const declared = specSlot(out, slot)
    const exists = Object.keys(declared).length > 0
    const proposal = inferSlot(slot, { nodeType, config, scope, spec: out, catalog })
    const personal = input.personal === true || isPersonal(slot)

    if (!exists) {
      out = withSlot(out, { ...proposal, pii: personal })
      continue
    }

    if (
      input.refresh &&
      !others.has(slot) &&
      proposal.from !== null &&
      declared.type !== proposal.type
    ) {
      out = withSlot(out, { ...proposal, pii: declared.pii === true || personal })
    } else if (personal && declared.pii !== true) {
      out = { ...out, context: { ...asObject(out.context), [slot]: { ...declared, pii: true } } }
    }
  }

  return out
}

interface WithRememberedSlotsInput {
  nodeId: string
  set: JsonObject
  spec: JsonObject
  catalog: InferenceCatalog
}

/**
 * The document with the values a SET remembers declared: a new name is
 * declared silently, typed from its value; a value declared as plain text (and filled by no
 * step's result) takes its value's type once it has one.
 */
export function withRememberedSlots({
  nodeId,
  set,
  spec,
  catalog,
}: WithRememberedSlotsInput): JsonObject {
  let out = spec
  const others = slotsSavedByOthers(spec, nodeId)

  for (const [key, value] of Object.entries(set)) {
    const slot = /^ctx\.([a-z_][a-zA-Z0-9_]*)$/.exec(key)?.[1]

    if (!slot) continue

    const declared = specSlot(out, slot)
    const proposal = inferSlot(slot, {
      nodeType: "SET",
      config: { set },
      scope: { set },
      value,
      spec: out,
      catalog,
    })

    if (Object.keys(declared).length === 0) {
      out = withSlot(out, { ...proposal, pii: isPersonal(slot) })
    } else if (
      declared.type === "string" &&
      declared.source === "COMPUTED" &&
      !others.has(slot) &&
      proposal.from !== null &&
      proposal.type !== "string"
    ) {
      out = withSlot(out, { ...proposal, pii: declared.pii === true })
    }
  }

  return out
}

/** The ctx path a typed name stands for: a path as typed, else the words as an id. */
export function rememberedKey(name: string): string {
  const text = name.trim()

  if (/^ctx(\.[a-z_][a-zA-Z0-9_]*)+$/.test(text)) return text

  if (/^[a-z_][a-zA-Z0-9_]*(\.[a-z_][a-zA-Z0-9_]*)*$/.test(text)) return `ctx.${text}`

  return `ctx.${slugOf({ name: text })}`
}
