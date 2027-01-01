/**
 * What each exit (edge label) means, in one plain line. Used wherever an exit is shown or picked:
 * node card chips, handle tooltips, and the
 * edge editors (they reuse `exitMeaning`). Dotted labels (`business_error.<code>`,
 * `hint.<source>`, `option.<id>`, `choice.<answer>`) are explained by their prefix. Engine-generic.
 */
import { isObject, lookup } from "@/shared/lib/guards"

import { answerExits } from "./handles"

const MEANINGS = {
  next: "the node finished normally",
  error: "something went wrong running this node",
  skip: "this node's 'run only if' condition was false, so it was skipped",
  timeout: "the time limit set on this node ran out",
  unknown: "the data needed to decide was missing",
  yes: "the customer said yes",
  no: "the customer said no",
  confirmed: "the system confirmed the action worked",
  failed: "the system said the action did not work",
  exhausted: "the customer gave no valid answer within the allowed tries",
  attachment: "the customer sent a file or photo instead of typing",
  low_confidence: "the AI was not sure enough about what it read",
  release: "the person handed the conversation back",
  sla_breach: "no person picked it up in time",
  turn: "the customer wrote while we were waiting",
} satisfies Record<string, string>

/** Per node type: where a label means something more specific than the general line. */
const BY_TYPE = {
  ACT: {
    unknown: "the system did not say whether the action worked; it is checked before anything else",
  },
  CHOOSE: { next: "the customer picked an answer that has no exit of its own" },
  FETCH: { error: "the system could not be reached or answered with an error" },
  WAIT_EVENT: { next: "the event arrived", timeout: "the event did not arrive in time" },
  WAIT_TIMER: { next: "the time is up" },
} satisfies Record<string, Record<string, string>>

const PREFIXES = {
  "business_error.": (code) =>
    code
      ? `the system refused with the business error ${code}`
      : "the system refused with a named business error",
  "hint.": (source) =>
    `an early, unconfirmed signal from ${source || "an event source"}; the wait keeps waiting`,
  "option.": (id) => `the customer picked the extra option "${id || "…"}"`,
  "choice.": (answer) => `the customer picked the answer "${answer || "…"}"`,
} satisfies Record<string, (rest: string) => string>

interface ExitMeaningInput {
  label: string
  type?: string
}

/** One plain line for `label` on a node of `type`; a subgraph outcome or other label gets a generic line. */
export function exitMeaning({ label, type }: ExitMeaningInput): string {
  const byType: Readonly<Record<string, string>> | undefined = type
    ? lookup(BY_TYPE, type)
    : undefined
  const specific = byType ? lookup(byType, label) : undefined

  if (specific) return specific

  const general = lookup(MEANINGS, label)

  if (general) return general

  for (const [prefix, explain] of Object.entries(PREFIXES)) {
    if (label.startsWith(prefix)) return explain(label.slice(prefix.length))
  }

  if (type === "SUBGRAPH") return `the ready-made flow ended with the outcome ${label}`

  if (type === "BRANCH") return `the case "${label}" matched`

  return `the node ended with ${label}`
}

interface ExitTitleInput {
  label: string
  type?: string
}

/** "label: meaning", for tooltips and option lists. */
export function exitTitle({ label, type }: ExitTitleInput): string {
  return `${label}: ${exitMeaning({ label, type })}`
}

/**
 * The help for a dotted prefix the author completes by typing. `business_error.` lists
 * `declaredCodes` (the tool's error codes) when there are any, else asks for the code by hand.
 */
export function prefixHelp(prefix: string, declaredCodes: readonly string[] = []): string {
  if (prefix === "business_error.") {
    return declaredCodes.length > 0
      ? `Pick one of the tool's error codes: ${declaredCodes.join(", ")}.`
      : "Type the error code the system returns (e.g. NOT_FOUND); the tool catalog does not list its codes, so check the connector's documentation."
  }

  if (prefix === "hint.")
    return "Name the event source; a hint is an early, unconfirmed signal and never ends the wait."

  if (prefix === "option.") return "The id of one of this node's extra options."

  if (prefix === "choice.") return "One of this node's answers, exactly as listed."

  return "Add a qualifier after the dot."
}

/**
 * Exits the node's own settings bring in: a time limit needs a `timeout` exit, a 'run only if'
 * condition needs a `skip` exit, each fixed answer of a CHOOSE has its own `choice.<answer>`
 * exit and each extra button its own `option.<id>` exit, so the card shows them as
 * soon as those are set.
 */
export function configuredExits(properties: Record<string, unknown> | undefined): string[] {
  if (!properties) return []

  const { _extra: stored } = properties
  const extra = isObject(stored) ? stored : {}
  const out: string[] = []

  // An AI investigation that runs out of time takes its `error` exit.
  if (properties.type !== "AGENT" && isSet(properties.timeout ?? extra.timeout)) out.push("timeout")

  if (isSet(properties.guard ?? extra.guard)) out.push("skip")

  out.push(...answerExits(properties.choices ?? extra.choices))
  out.push(...optionExits(properties.extra_options ?? extra.extra_options))

  return out
}

function isSet(v: unknown): boolean {
  return v !== undefined && v !== null && !(typeof v === "string" && v.trim() === "")
}

/**
 * One exit per extra button of a CHOOSE (`option.<id>`), from its
 * `extra_options` (a list, or the list as JSON text the way canvas properties hold it).
 */
export function optionExits(options: unknown): string[] {
  let list = options

  if (typeof list === "string") {
    try {
      list = JSON.parse(list)
    } catch {
      return []
    }
  }

  if (!Array.isArray(list)) return []

  return list.flatMap((o) => {
    const id = isObject(o) ? o.id : null

    return typeof id === "string" && id !== "" ? [`option.${id}`] : []
  })
}
