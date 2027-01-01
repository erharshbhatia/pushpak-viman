/**
 * Duplicate prevention for an ACT, automatic: the key is
 * built from the action's identity inputs — the inputs the tool marks as identifying the
 * request, else all its required inputs — as the node gives them, plus the
 * traversal, behind the node's name:
 *
 *   'open_ticket:' + ctx.account.account_id + ':' + ctx.issue + ':' + traversal.id
 *
 * so the same request for the same customer and issue is never sent twice in one traversal,
 * and a second, different request in the same conversation is not mistaken for the first
 * (the old "once per conversation" and "once per customer + type" presets got both wrong).
 * A key the author wrote themselves is kept and shown as their own. Pure.
 */

import { parseStringLiteral, slugOf } from "@/entities/flow"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

/** A tool input as the automatic key sees it. */
export interface KeyInput {
  name: string
  type: string
  required: boolean
  /** The tool marks the input as identifying the request (`identity_inputs`). */
  identity?: boolean
}

/** A catalog tool as far as the key needs it: its inputs and the names it marks as identity. */
export interface KeyTool {
  inputs: readonly { name: string; type: string; required: boolean }[]
  /** The inputs that make one call a different effect from another. */
  identity_inputs?: readonly string[] | null
}

/** The tool's inputs for the key, with `identity` set from the catalog's `identity_inputs`. */
export function keyInputsOf(tool: KeyTool): KeyInput[] {
  const identity = new Set(tool.identity_inputs ?? [])

  return tool.inputs.map((i) => ({
    name: i.name,
    type: i.type,
    required: i.required,
    identity: identity.has(i.name),
  }))
}

const STRING_TYPES = /^(string|enum\[.*\])$/

/** The inputs that identify the request: the marked ones, else every required one. */
export function identityInputs(inputs: readonly KeyInput[]): KeyInput[] {
  const marked = inputs.filter((i) => i.identity === true)

  return marked.length > 0 ? marked : inputs.filter((i) => i.required)
}

function part(input: KeyInput, value: JsonValue | undefined): string | null {
  if (typeof value === "number" || typeof value === "boolean") return `'${String(value)}'`

  if (typeof value !== "string" || value.trim() === "") return null

  const source = value.trim()
  const plain = /^[A-Za-z0-9_.']+$/.test(source) || parseStringLiteral(source) !== null

  if (STRING_TYPES.test(input.type.trim())) return plain ? source : `(${source})`

  return `string(${source})`
}

interface DefaultKeyInput {
  name: string
  inputs: readonly KeyInput[]
  values: JsonObject
}

/**
 * The automatic key for the step named `name` (its typed name or its id) with these inputs and
 * their values. The name is written as an id (`'open_ticket:'`), never as typed words: a key
 * made under the palette's "Do an action in a system" read as the author's own rule.
 */
export function defaultKey({ name, inputs, values }: DefaultKeyInput): string {
  const parts = identityInputs(inputs).flatMap((input) => {
    const written = part(input, values[input.name])

    return written !== null ? [written] : []
  })

  return [
    `'${slugOf({ name, fallback: "step" })}:'`,
    ...parts.flatMap((p) => [p, "':'"]),
    "traversal.id",
  ].join(" + ")
}

/** The name a step's automatic key is made under: its typed name, else its id. */
export function keyName(config: JsonObject, nodeId: string): string {
  return typeof config.title === "string" && config.title.trim() !== "" ? config.title : nodeId
}

/** The leading name of a key, whatever it was written as (an id, or words an older build kept). */
const PREFIX = /^'[^'\\]*:' \+ /

interface RenamedKeyInput {
  source: string
  name: string
}

/** `source` with its leading name replaced by `name` (an automatic key that follows a rename). */
export function renamedKey({ source, name }: RenamedKeyInput): string {
  return PREFIX.test(source)
    ? source.replace(PREFIX, `'${slugOf({ name, fallback: "step" })}:' + `)
    : source
}

interface IsAutomaticKeyInput {
  source: string
  inputs: readonly KeyInput[]
  values: JsonObject
}

/** Whether `source` is an automatic key for these values (whatever node name it was made under). */
export function isAutomaticKey({ source, inputs, values }: IsAutomaticKeyInput): boolean {
  if (source.trim() === "") return true

  return (
    source.replace(PREFIX, "") === defaultKey({ name: "x", inputs, values }).replace(PREFIX, "")
  )
}

/** The identity inputs a key uses, for "how is this kept unique?". */
export function keyInputNames(inputs: readonly KeyInput[], values: JsonObject): string[] {
  return identityInputs(inputs).flatMap((input) =>
    part(input, values[input.name]) !== null ? [input.name] : [],
  )
}
