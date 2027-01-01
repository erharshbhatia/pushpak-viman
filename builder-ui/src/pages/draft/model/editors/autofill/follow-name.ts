/**
 * What a step derives from its name follows the name:
 * a step dropped from the palette is first called after the palette ("Do an action in a
 * system"), so the value it saves and its duplicate-prevention key were made under that name
 * (`ctx.do_an_action_in_a_system`, `'Do an action in a system:' + …`) and stayed there after the
 * author typed "Open ticket". When the author renames the step, both follow the new name, as
 * long as they are still the automatic ones:
 *
 * - the saved value is renamed only while it carries the old name, only this step fills it and
 *   nothing else reads it yet (a value other steps already use keeps its name, so nothing
 *   breaks);
 * - the key's leading name is replaced while it still names the old name.
 *
 * Engine-generic. Pure.
 */

import { slugOf, uniqueId, specContext } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { renameSettingsName } from "../../graph/rename"
import { renamedKey } from "../../values/idempotency"
import { slotOfPath } from "../inline/model"
import { slotsSavedByOthers } from "./save-slot"

/** A renamed step, its config and the document it lives in. */
export interface FollowNameInput {
  nodeId: string
  /** The step's config as the panel holds it. */
  config: JsonObject
  /** The document (with every node), for who else saves or reads a value. */
  spec: JsonObject
  /** The name before and after the edit ('' when the step has no name of its own). */
  from: string
  to: string
}

/** The step's config and the document after its saved value followed the new name. */
export interface Followed {
  config: JsonObject
  /** The document with the renamed value's declaration (the same object when nothing changed). */
  spec: JsonObject
}

interface BaseOfInput {
  name: string
  nodeId: string
}

/** The name the automatic parts are made under: the typed name, else the step's id. */
function baseOf({ name, nodeId }: BaseOfInput): string {
  return name.trim() || nodeId
}

interface MadeFromInput {
  slot: string
  base: string
  suffix: string
}

/** Whether `slot` is the automatic slot for `base` (`base`, `base_2`, …, or `base_<suffix>`). */
function madeFrom({ slot, base, suffix }: MadeFromInput): boolean {
  const stem = slugOf({ name: suffix ? `${base}_${suffix}` : base, fallback: "result" })

  return slot === stem || new RegExp(`^${stem}_\\d+$`).test(slot)
}

interface ReadElsewhereInput {
  spec: JsonObject
  nodeId: string
  slot: string
}

/** Whether anything but this step's own config and the slot's declaration mentions `ctx.<slot>`. */
function readElsewhere({ spec, nodeId, slot }: ReadElsewhereInput): boolean {
  const nodes = { ...asObject(spec.nodes) }

  delete nodes[nodeId]
  const context = { ...asObject(spec.context) }

  delete context[slot]
  const rest = JSON.stringify({ ...spec, nodes, context })

  return new RegExp(`\\bctx\\.${slot}\\b`).test(rest)
}

interface Renamed {
  target: string
  spec: JsonObject
}

interface FollowSlotInput {
  target: unknown
  input: FollowNameInput
  spec: JsonObject
  taken: Set<string>
  suffix: string
}

/** The new save target for `target`, or null when it stays. */
function followSlot({ target, input, spec, taken, suffix }: FollowSlotInput): Renamed | null {
  if (typeof target !== "string") return null

  const slot = slotOfPath(target)

  if (!slot || target !== `ctx.${slot}`) return null

  const from = baseOf({ name: input.from, nodeId: input.nodeId })
  const to = baseOf({ name: input.to, nodeId: input.nodeId })

  if (
    !madeFrom({ slot, base: from, suffix }) ||
    taken.has(slot) ||
    readElsewhere({ spec, nodeId: input.nodeId, slot })
  )
    return null

  const declared = new Set(Object.keys(specContext(spec)))

  declared.delete(slot)
  const next = uniqueId(slugOf({ name: suffix ? `${to}_${suffix}` : to, fallback: "result" }), [
    ...taken,
    ...declared,
  ])

  if (next === slot) return null

  const renamed =
    slot in specContext(spec)
      ? renameSettingsName({ spec, kind: "context", from: slot, to: next })
      : spec

  return { target: `ctx.${next}`, spec: renamed }
}

/** `input.config` and `input.spec` with the saved value and the key following the new name. */
export function followName(input: FollowNameInput): Followed {
  const { config, nodeId } = input
  let spec = input.spec
  let next = config
  const taken = slotsSavedByOthers(spec, nodeId)
  const calls = asObject(config.calls)

  if (Object.keys(calls).length > 0) {
    const keys = Object.keys(calls)
    const out: JsonObject = {}
    let changed = false

    for (const key of keys) {
      const call = asObject(calls[key])
      const renamed = followSlot({
        target: call.save_as,
        input,
        spec,
        taken,
        suffix: keys.length > 1 ? key : "",
      })

      if (renamed) {
        spec = renamed.spec
        changed = true
        out[key] = { ...call, save_as: renamed.target }
      } else out[key] = defined(calls[key], "calls[key]")
    }

    if (changed) next = { ...next, calls: out }
  } else {
    const renamed = followSlot({ target: config.save_as, input, spec, taken, suffix: "" })

    if (renamed) {
      spec = renamed.spec
      next = { ...next, save_as: renamed.target }
    }
  }

  const key = config.idempotency_key

  if (typeof key === "string") {
    const from = baseOf({ name: input.from, nodeId })
    const leading = [`'${slugOf({ name: from, fallback: "step" })}:' + `, `'${from}:' + `]

    if (leading.some((l) => key.startsWith(l))) {
      const followed = renamedKey({ source: key, name: baseOf({ name: input.to, nodeId }) })

      if (followed !== key) next = { ...next, idempotency_key: followed }
    }
  }

  return { config: next, spec }
}
