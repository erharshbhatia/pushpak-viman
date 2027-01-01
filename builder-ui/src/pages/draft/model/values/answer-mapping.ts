/**
 * Matching a question's answers to the choices a system input accepts. A question saves the
 * answer's own value (`slow_job`); an input with a fixed set of values (`enum[GPU_ERROR,
 * VOLTAGE]`) accepts only those, so filling one from the other fails at run time ("invalid
 * input"). The builder matches each answer to a choice by name (case, underscores and spaces
 * ignored, then by label similarity), shows the pairs in words, and stores the result as the
 * expression the engine already evaluates, a chain of `==` tests:
 *
 *   ctx.issue == 'gpu_error' ? 'GPU_ERROR' : ctx.issue == 'slow_job' ? 'SLOW_JOB' : ''
 *
 * which `readMapping` reads back (only the shape written here). Engine-generic
 * and pure: matching is by words only.
 */

import { quoteString, parseStringLiteral, specNodes } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import { readAnswers, type Answer } from "../editors/answers/answers"
import { parseTypeExpr } from "../types/type-expr"

/** One value a system input accepts, with its words. */
export interface Choice {
  /** The value the system accepts (stored). */
  value: string
  /** Its words ("GPU error"). */
  label: string
}

/** answer value → the choice value it stands for (absent: not matched yet). */
export type Pairs = Readonly<Record<string, string>>

const ROOT_SLOT = /^ctx\.([A-Za-z_][A-Za-z0-9_]*)$/

interface ChoicesOfTypeInput {
  type: string | null | undefined
  labels: Readonly<Record<string, string>> | null | undefined
  humanise: (value: string) => string
}

/** The values of an input's `enum[...]` type with their words, or null for any other type. */
export function choicesOfType({ type, labels, humanise }: ChoicesOfTypeInput): Choice[] | null {
  const model = type ? parseTypeExpr(type) : null

  if (!model || model.base !== "enum" || model.list || model.enumValues.length === 0) return null

  return model.enumValues.map((value) => ({
    value,
    label: labels?.[value]?.trim() || humanise(value),
  }))
}

/** The slot a plain `ctx.<slot>` path names, or null. */
export function slotOfValue(value: JsonValue | undefined): string | null {
  return typeof value === "string" ? (ROOT_SLOT.exec(value)?.[1] ?? null) : null
}

/** The fixed answers of the questions that save into `slot` (their values with their words). */
export function answersOfSlot(spec: JsonObject, slot: string): Answer[] {
  const out: Answer[] = []

  for (const { type, saveAs, stored } of specNodes(spec)) {
    if (type !== "CHOOSE" || saveAs !== `ctx.${slot}` || !Array.isArray(stored.choices)) continue

    for (const answer of readAnswers({ config: stored, spec }).answers) {
      if (!out.some((a) => a.id === answer.id)) out.push(answer)
    }
  }

  return out
}

const words = (text: string): string[] =>
  text
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean)

const squash = (text: string): string => words(text).join("")

/** How alike two phrases are, 0 to 1: shared words over the longer phrase's words. */
function similarity(a: string, b: string): number {
  const left = new Set(words(a))
  const right = new Set(words(b))

  if (left.size === 0 || right.size === 0) return 0

  const shared = [...left].filter((w) => right.has(w)).length

  return shared / Math.max(left.size, right.size)
}

/** The choice `answer` stands for: the same name, else the most alike words; null when unclear. */
export function matchChoice(answer: Answer, choices: readonly Choice[]): Choice | null {
  const names = new Set([squash(answer.id), squash(answer.label)])
  const same = choices.filter((c) => names.has(squash(c.value)) || names.has(squash(c.label)))

  if (same.length === 1) return defined(same[0], "same[0]")

  if (same.length > 1) return null

  const scored = choices
    .map((choice) => ({
      choice,
      score: Math.max(
        ...[answer.id, answer.label].flatMap((a) =>
          [choice.value, choice.label].map((c) => similarity(a, c)),
        ),
      ),
    }))
    .toSorted((x, y) => y.score - x.score)
  const [best, next] = scored

  return best && best.score >= 0.5 && (!next || next.score < best.score) ? best.choice : null
}

/** Each answer paired with the choice it matches (unmatched answers are left out). */
export function matchAll(answers: readonly Answer[], choices: readonly Choice[]): Pairs {
  const out: Record<string, string> = {}

  for (const answer of answers) {
    const found = matchChoice(answer, choices)

    if (found) out[answer.id] = found.value
  }

  return out
}

/** Whether every answer has a pair. */
export function isComplete(answers: readonly Answer[], pairs: Pairs): boolean {
  return answers.every((a) => pairs[a.id] !== undefined)
}

interface MappingExpressionInput {
  slot: string
  answers: readonly Answer[]
  pairs: Pairs
}

/** The expression that turns the slot's answer into the choice (see the module comment). */
export function mappingExpression({ slot, answers, pairs }: MappingExpressionInput): string {
  const tests = answers.map(
    (a) => `ctx.${slot} == ${quoteString(a.id)} ? ${quoteString(pairs[a.id] ?? "")} : `,
  )

  return `${tests.join("")}''`
}

/** The slot and pairs of an expression `mappingExpression` wrote, or null for any other text. */
export function readMapping(source: JsonValue | undefined): { slot: string; pairs: Pairs } | null {
  if (typeof source !== "string") return null

  const test = /ctx\.([A-Za-z_][A-Za-z0-9_]*) == ('(?:[^'\\]|\\.)*') \? ('(?:[^'\\]|\\.)*') : /y
  const pairs: Record<string, string> = {}
  let slot: string | null = null
  let at = 0

  for (;;) {
    test.lastIndex = at
    const found = test.exec(source)

    if (!found) break

    if (slot !== null && slot !== found[1]) return null

    slot = defined(found[1], "found[1]")
    const answer = parseStringLiteral(defined(found[2], "found[2]"))
    const choice = parseStringLiteral(defined(found[3], "found[3]"))

    if (answer === null || choice === null) return null

    pairs[answer] = choice
    at = test.lastIndex
  }

  return slot !== null && source.slice(at) === "''" ? { slot, pairs } : null
}

interface UnfitAnswersInput {
  answers: readonly Answer[]
  pairs: Pairs
  choices: readonly Choice[]
}

/** Answers whose pair is not one of the choices (a stale mapping after the choices changed). */
export function unfitAnswers({ answers, pairs, choices }: UnfitAnswersInput): Answer[] {
  return answers.filter((a) => !choices.some((c) => c.value === pairs[a.id]))
}

interface DescribePairsInput {
  answers: readonly Answer[]
  pairs: Pairs
  choices: readonly Choice[]
}

/** The plain-words rows: "GPU error → GPU error". */
export function describePairs({ answers, pairs, choices }: DescribePairsInput): string[] {
  return answers.map(
    (a) => `${a.label} → ${choices.find((c) => c.value === pairs[a.id])?.label ?? "not matched"}`,
  )
}

interface ValueForInputInput {
  path: string
  choices: readonly Choice[] | null
  spec: JsonObject
}

/**
 * The value an input filled from `path` should hold: when the input takes a fixed set of
 * choices and the path is a question's slot whose answers all match, the generated mapping;
 * otherwise `path` unchanged (the author is asked to match the rest in the row).
 */
export function valueForInput({ path, choices, spec }: ValueForInputInput): string {
  const slot = slotOfValue(path)

  if (!slot || !choices) return path

  const answers = answersOfSlot(spec, slot)

  if (answers.every((a) => choices.some((c) => c.value === a.id))) return path

  const pairs = matchAll(answers, choices)

  return isComplete(answers, pairs) ? mappingExpression({ slot, answers, pairs }) : path
}
