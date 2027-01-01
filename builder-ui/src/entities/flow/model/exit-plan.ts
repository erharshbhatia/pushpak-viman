/**
 * Exits as a story card shows them:
 * each exit (edge label) in plain words, in business order, and only the exits that can happen.
 * The edge label stays the handle id and the document key; only the text changes.
 *
 * - Words: `next` → "Then", `timeout` → "If time runs out", `turn` → "If the customer writes
 *   meanwhile", `business_error.NOT_FOUND` → the error's label from the catalog, else "Not found",
 *   a switch value → its label, else the code in words; a CHOOSE answer's own exit
 *   `choice.<answer>` → its button label, and then `next` → "Any other answer".
 * - Order: the success path first, then switch values in their declared order (enum order),
 *   a CHOOSE's answers in the order it lists them (then "Any other answer") and business errors
 *   in the order the tool declares them, then the other outcomes, then the common exits. Never by label length or storage order (Postgres JSONB reorders keys).
 * - Can happen: `skip` needs a 'run only if' condition; `timeout`, `unknown` and `error` only
 *   on node types where they can fire; a switch BRANCH has no `next`, a condition BRANCH no
 *   `default`. An exit already in use always shows.
 *
 * Pure; engine-generic: labels and codes come from the document and the catalog.
 */
import { lookup } from "@/shared/lib/guards"

import { humanise } from "./words"

/** What the words and the order of one node's exits depend on. */
export interface ExitContext {
  type: string
  /** Switch values in declared order (a BRANCH on an enum field). */
  caseOrder?: readonly string[]
  /** Plain labels of switch values (from the catalog when it has them). */
  caseLabels?: Readonly<Record<string, string>>
  /** The node's tools' business errors, in declared order, with labels when the catalog has them. */
  businessErrors?: readonly { code: string; label?: string | undefined }[]
  /** `max_attempts` of a COLLECT, for "After 3 tries". */
  maxAttempts?: number | undefined
  /** Plain names of extra options (`option.<id>`). */
  optionLabels?: Readonly<Record<string, string>>
  /** A CHOOSE's fixed answers, in listed order (each may have a `choice.<answer>` exit). */
  answers?: readonly string[]
  /** The button label of each fixed answer. */
  answerLabels?: Readonly<Record<string, string>>
}

const CHOICE = "choice."

const PLAIN = {
  next: "Then",
  // The panels' words: one wording on the card and in the panel.
  error: "If something goes wrong",
  skip: "If skipped",
  timeout: "If time runs out",
  unknown: "If information it needs is missing",
  yes: "Yes",
  no: "No",
  confirmed: "It worked",
  failed: "It did not work",
  exhausted: "After too many tries",
  attachment: "Sends a file",
  low_confidence: "If the AI is not sure",
  release: "When the person hands back",
  sla_breach: "If nobody picks up in time",
  turn: "If the customer writes meanwhile",
  default: "Anything else",
} satisfies Record<string, string>

const BY_TYPE = {
  ACT: { unknown: "Not sure it worked" },
  FETCH: { next: "Found", error: "If the system fails" },
  COLLECT: { next: "Answered" },
  CHOOSE: { next: "Picked" },
  WAIT_EVENT: { next: "When the update arrives", timeout: "If no update arrives in time" },
  WAIT_TIMER: { next: "When the time is up" },
  EXTRACT: { next: "Read" },
  BRANCH: { true: "Yes", false: "No" },
} satisfies Record<string, Record<string, string>>

/** One exit in plain words, for a card chip, a decision row or a picker. */
export function exitText(label: string, ctx: ExitContext): string {
  if (label.startsWith(CHOICE)) {
    const answer = label.slice(CHOICE.length)

    return ctx.answerLabels?.[answer] ?? (humanise(answer) || answer)
  }

  if (label === "next" && ctx.type === "CHOOSE" && ctx.answers?.length) return "Any other answer"

  const byType: Readonly<Record<string, string>> | undefined = lookup(BY_TYPE, ctx.type)
  const typed = byType ? lookup(byType, label) : undefined

  if (typed) return typed

  if (label === "exhausted" && ctx.maxAttempts) return `After ${ctx.maxAttempts} tries`

  const plain = lookup(PLAIN, label)

  if (plain) return plain

  if (label.startsWith("business_error.")) {
    const code = label.slice("business_error.".length)
    const declared = ctx.businessErrors?.find((e) => e.code === code)

    return declared?.label?.trim() || humanise(code) || "A refusal"
  }

  if (label.startsWith("hint."))
    return `Early signal: ${humanise(label.slice("hint.".length)).toLowerCase()}`

  if (label.startsWith("option.")) {
    const id = label.slice("option.".length)

    return ctx.optionLabels?.[id] ?? humanise(id)
  }

  const caseLabel = ctx.caseLabels?.[label]

  if (caseLabel) return caseLabel

  return humanise(label) || label
}

/** Fixed labels in business order; dynamic ones (cases, outcomes, errors) slot in by group. */
const ORDER = [
  "next",
  "yes",
  "no",
  "confirmed",
  "failed",
  "attachment",
  "low_confidence",
  "release",
  "sla_breach",
  "timeout",
  "turn",
  "exhausted",
  "unknown",
  "error",
  "skip",
] as const
const COMMON_TAIL = new Set(["timeout", "turn", "exhausted", "unknown", "error", "skip"])

interface RankInput {
  label: string
  ctx: ExitContext
  original: number
}

/** Sort key: [group, index]. Group 0 = before the outcomes, 1 = outcomes, 2 = after. */
function rank({ label, ctx, original }: RankInput): [number, number] {
  // "Anything else" closes the list of cases, before the other exits.
  if (label === "default") return [1, 900]

  // A CHOOSE's answers in listed order, then "Any other answer".
  if (label.startsWith(CHOICE)) {
    const at = ctx.answers?.indexOf(label.slice(CHOICE.length)) ?? -1

    return [1, 100 + (at < 0 ? 300 + original : at)]
  }

  if (label === "next" && ctx.type === "CHOOSE" && ctx.answers?.length) return [1, 850]

  const fixed = ORDER.findIndex((o) => o === label)

  if (fixed >= 0) return [COMMON_TAIL.has(label) ? 2 : 0, fixed]

  if (label.startsWith("business_error.")) {
    const at = ctx.businessErrors?.findIndex((e) => `business_error.${e.code}` === label) ?? -1

    return [1, 1000 + (at < 0 ? 500 + original : at)]
  }

  if (label.startsWith("option.") || label.startsWith("hint.")) return [1, 2000 + original]

  const at = ctx.caseOrder?.indexOf(label) ?? -1

  return [1, at < 0 ? 600 + original : at]
}

/** `items` in the business order of their labels (stable for labels that rank the same). */
export function orderExits<T extends { label: string }>(
  items: readonly T[],
  ctx: ExitContext,
): T[] {
  return items
    .map((item, i) => ({ item, key: rank({ label: item.label, ctx, original: i }) }))
    .toSorted((a, b) => a.key[0] - b.key[0] || a.key[1] - b.key[1])
    .map((x) => x.item)
}

/** Node types where each common exit can fire (an exit in use always shows). An AGENT that runs out of time takes `error`. */
const TIMEOUT_TYPES = new Set([
  "FETCH",
  "ACT",
  "EXTRACT",
  "COLLECT",
  "CONFIRM",
  "CHOOSE",
  "WAIT_EVENT",
])
const UNKNOWN_TYPES = new Set(["ACT", "DECIDE", "BRANCH", "SET"])
const ERROR_TYPES = new Set([
  "FETCH",
  "ACT",
  "AGENT",
  "EXTRACT",
  "SUBGRAPH",
  "SET",
  "DECIDE",
  "BRANCH",
])

/** What decides which common exits can fire on a node. */
interface FireFacts {
  type: string
  /** The node has a 'run only if' condition. */
  guarded: boolean
  /** A BRANCH that switches on a field's value. */
  switched: boolean
}

/** Whether a time limit can end this kind of step (the panel and the drawer offer "If time runs out"). */
export function canTimeOut(type: string): boolean {
  return TIMEOUT_TYPES.has(type)
}

/** Whether an exit can happen on this node (so it may be offered on the card). */
export function canFire(label: string, facts: FireFacts): boolean {
  switch (label) {
    case "skip":
      return facts.guarded
    case "timeout":
      return TIMEOUT_TYPES.has(facts.type)
    case "unknown":
      return UNKNOWN_TYPES.has(facts.type) || facts.guarded
    case "error":
      return ERROR_TYPES.has(facts.type)
    case "next":
      return !(facts.type === "BRANCH" && facts.switched)
    case "default":
      return facts.type !== "BRANCH" || facts.switched
    default:
      return true
  }
}
