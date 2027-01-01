import { specHeader, specNodes, specSlot } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
/**
 * A reusable part's interface worked out from its cards: the outcomes are its Finish cards'
 * outcomes, the declared ones first, then the new ones in card order; what it gives back is every
 * name a Finish card returns; what it takes is every `input.<name>` its cards read. Nobody types outcome codes or
 * field lists. What the author (or a developer) declared is kept: a declared field keeps its
 * type and "required"; a new one gets the type of the saved value it returns (`ctx.<slot>`'s
 * declared type, or an input's), else text. Outcomes follow the Finish cards exactly once there
 * is one, so a removed ending never lingers for callers. Root graphs are returned unchanged. Pure.
 */
import { asObject, canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

const INPUT_READ = /(?<![\w.])input\.([A-Za-z_]\w*)/g

function strings(value: JsonValue | undefined, out: string[] = []): string[] {
  if (typeof value === "string") out.push(value)
  else if (Array.isArray(value)) value.forEach((v) => strings(v, out))
  else if (value !== null && typeof value === "object")
    Object.values(value).forEach((v) => strings(v, out))

  return out
}

/** The names `input.<name>` reads across the cards and messages, in first-read order. */
export function inputsRead(spec: JsonObject): string[] {
  const found: string[] = []

  for (const text of [
    ...strings(spec.nodes),
    ...strings(spec.responses),
    ...strings(spec.policies),
  ]) {
    for (const match of text.matchAll(INPUT_READ)) {
      const name = defined(match[1], "match[1]")

      if (!found.includes(name)) found.push(name)
    }
  }

  return found
}

interface Finish {
  outcome: string
  output: JsonObject
}

function finishes(spec: JsonObject): Finish[] {
  return specNodes(spec).flatMap(({ type, outcome, stored }) => {
    if (type !== "COMPLETE" || outcome === null || outcome.trim() === "") return []

    return [{ outcome, output: asObject(stored.output) }]
  })
}

interface TypeOfValueInput {
  expression: JsonValue | undefined
  spec: JsonObject
  inputs: JsonObject
}

/** The type a returned value has: a saved value's declared type, an input's, else text. */
function typeOfValue({ expression, spec, inputs }: TypeOfValueInput): string {
  if (typeof expression !== "string") return "string"

  const slot = /^ctx\.([A-Za-z_]\w*)$/.exec(expression.trim())

  if (slot) {
    const declared = specSlot(spec, defined(slot[1], "slot[1]")).type

    if (typeof declared === "string" && declared) return declared
  }

  const input = /^input\.([A-Za-z_]\w*)$/.exec(expression.trim())

  if (input) {
    const declared = asObject(inputs[defined(input[1], "input[1]")]).type

    if (typeof declared === "string" && declared) return declared
  }

  return "string"
}

/** The interface the cards imply, keeping what was declared (see the module comment). */
export function derivedInterface(spec: JsonObject): JsonObject {
  const declared = asObject(spec.interface)
  const inputs: JsonObject = { ...asObject(declared.inputs) }

  for (const name of inputsRead(spec)) {
    if (!(name in inputs)) inputs[name] = { type: "string", required: true }
  }

  const outputs: JsonObject = { ...asObject(declared.outputs) }
  const ends = finishes(spec)

  for (const end of ends) {
    for (const [name, expression] of Object.entries(end.output)) {
      if (!(name in outputs))
        outputs[name] = { type: typeOfValue({ expression, spec, inputs }), required: false }
    }
  }

  const declaredOutcomes = Array.isArray(declared.outcomes)
    ? declared.outcomes.filter((o): o is string => typeof o === "string")
    : []
  const ended = [...new Set(ends.map((e) => e.outcome))]
  // The declared order is kept: the stored document does not keep the order of the cards.
  const outcomes =
    ends.length > 0
      ? [
          ...declaredOutcomes.filter((o) => ended.includes(o)),
          ...ended.filter((o) => !declaredOutcomes.includes(o)),
        ]
      : declaredOutcomes

  return { ...declared, inputs, outputs, outcomes }
}

/** `spec` with its interface derived when it is a reusable part (the same object when nothing changes). */
export function withDerivedInterface(spec: JsonObject): JsonObject {
  if (specHeader(spec).kind !== "SUBGRAPH") return spec

  const next = derivedInterface(spec)

  return canonical(next) === canonical(spec.interface ?? null) ? spec : { ...spec, interface: next }
}
