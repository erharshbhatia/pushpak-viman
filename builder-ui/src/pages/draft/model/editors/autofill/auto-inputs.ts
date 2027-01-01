/**
 * Inputs filled in by themselves: when an author picks
 * a tool (or a subgraph), every required input gets a row, and an input is filled when exactly
 * one saved value matches it by name and type. Values the customer gave or that identified
 * them (a slot saved by a question, a ready-made flow or a calculation) rank above values a
 * lookup echoed back, so `account_id` takes the identified account's id, not the id inside an
 * earlier lookup's result. The node's own result never feeds its inputs. Engine-generic:
 * matching is by name and type only. Pure.
 *
 * Path-aware: when the scope says what is saved before the
 * node (`availability`, from `entities/flow/model/slot-flow.ts`), a value saved on no path into the node (a
 * sibling branch, a refusal path, a later step) is never offered; one saved on every path ranks
 * first; and only such a value is picked by itself. A value saved on some paths only is offered
 * but left for the author ("Still needed"), never guessed.
 */
import type { ScopeEntry } from "@/entities/flow"
import { humanise, specContext } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { choicesOfType, valueForInput } from "../../values/answer-mapping"
import { typeFits } from "../../values/value-mode"

/** A tool or flow input as the auto-fill sees it. */
export interface InputSpec {
  name: string
  type: string
  required: boolean
  /** The catalog's plain label ("What the customer said") and help, when it has them. */
  title?: string | null
  description?: string | null
  /** Words for the values of an `enum[...]` type (value → label). */
  enumLabels?: Readonly<Record<string, string>> | null
}

/** An input's label: the catalog's title, else its name in words. */
export function inputLabel(
  input: Pick<InputSpec, "name" | "title">,
  toWords: (name: string) => string,
): string {
  return input.title?.trim() || toWords(input.name)
}

/** How trustworthy a candidate is (lower first). */
type Rank = 0 | 1 | 2 | 3

/** A saved value that could fill an input, ranked by how much to trust it. */
export interface Candidate {
  path: string
  type: string | null
  rank: Rank
  /** Saved on every path into the node (or not known), versus on some paths only. */
  always: boolean
}

const IDENTIFIED_SOURCES = new Set(["CUSTOMER", "COMPUTED", "MODEL"])

function lastSegment(path: string): string {
  return path.split(".").pop() ?? path
}

function slotOf(path: string): string | null {
  return /^ctx\.([A-Za-z_][A-Za-z0-9_]*)/.exec(path)?.[1] ?? null
}

interface NamedLikeInput {
  path: string
  input: string
}

/** Whether `path` is named like `input`: the same last name, or a slot whose name contains it as whole words. */
function namedLike({ path, input }: NamedLikeInput): boolean {
  if (lastSegment(path) === input) return true

  const slot = /^ctx\.([A-Za-z_][A-Za-z0-9_]*)$/.exec(path)?.[1]

  return slot !== undefined && `_${slot}_`.includes(`_${input}_`)
}

interface CandidatesForInput {
  input: InputSpec
  scope: readonly ScopeEntry[]
  spec: JsonObject
  ownSlots?: readonly string[]
}

/**
 * Saved values that can feed `input`, best first: the slot named like the input; an identified
 * value named like it (a field of a slot the customer gave or a flow identified, or a slot such
 * as `ask_account_id_or_email` whose name has the input's name in it); a field of a looked-up
 * slot; then a built-in or subgraph input.
 */
export function candidatesFor({
  input,
  scope,
  spec,
  ownSlots = [],
}: CandidatesForInput): Candidate[] {
  const context = specContext(spec)
  const out: Candidate[] = []

  for (const entry of scope) {
    if (entry.origin === "local" || entry.origin === "params") continue

    if (entry.availability === "never") continue

    if (!namedLike({ path: entry.path, input: input.name })) continue

    if (!typeFits({ found: entry.type, expected: input.type })) continue

    const slot = slotOf(entry.path)

    if (slot && ownSlots.includes(slot)) continue

    let rank: Rank

    if (entry.origin !== "context") rank = 3
    else if (entry.path === `ctx.${input.name}`) rank = 0
    else {
      const source = asObject(context[slot ?? ""]).source

      rank = typeof source === "string" && IDENTIFIED_SOURCES.has(source) ? 1 : 2
    }

    out.push({
      path: entry.path,
      type: entry.type,
      rank,
      always: entry.availability !== "sometimes",
    })
  }

  return out.toSorted(
    (a, b) =>
      Number(b.always) - Number(a.always) || a.rank - b.rank || a.path.length - b.path.length,
  )
}

interface AutoValueInput {
  input: InputSpec
  scope: readonly ScopeEntry[]
  spec: JsonObject
  ownSlots?: readonly string[]
}

/** The one candidate to fill `input` with, or null when there is none or the best are tied. */
export function autoValue({ input, scope, spec, ownSlots = [] }: AutoValueInput): string | null {
  const found = candidatesFor({ input, scope, spec, ownSlots })
  const best = found[0]

  if (!best || !best.always) return null

  const tied = found.filter((c) => c.always && c.rank === best.rank)

  return tied.length === 1 ? best.path : null
}

interface AutoFillInputsInput {
  inputs: readonly InputSpec[]
  current: JsonObject
  scope: readonly ScopeEntry[]
  spec: JsonObject
  ownSlots?: readonly string[]
}

/**
 * The input map with a row for every required input and every empty input filled when it has
 * one clear match. Rows that already hold a value are never changed. A value from a question
 * into an input with fixed system choices is matched answer by answer (`model/values/answer-mapping.ts`).
 */
export function autoFillInputs({
  inputs,
  current,
  scope,
  spec,
  ownSlots = [],
}: AutoFillInputsInput): JsonObject {
  const out: JsonObject = { ...current }

  for (const input of inputs) {
    const value = out[input.name]
    const empty = value === undefined || value === null || value === ""

    if (!empty) continue

    const found = autoValue({ input, scope, spec, ownSlots })

    if (found)
      out[input.name] = valueForInput({
        path: found,
        choices: choicesOfType({ type: input.type, labels: input.enumLabels, humanise }),
        spec,
      })
    else if (input.required && !(input.name in out)) out[input.name] = ""
  }

  return out
}

interface IsAutoValueInput {
  input: InputSpec
  value: unknown
  scope: readonly ScopeEntry[]
  spec: JsonObject
  ownSlots?: readonly string[]
}

/** Whether `value` is what `autoValue` would pick for `input` (the row shows it as automatic). */
export function isAutoValue({
  input,
  value,
  scope,
  spec,
  ownSlots = [],
}: IsAutoValueInput): boolean {
  return (
    typeof value === "string" &&
    value !== "" &&
    autoValue({ input, scope, spec, ownSlots }) === value
  )
}
