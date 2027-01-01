import { defined } from "@/shared/lib/defined"
/**
 * A condition in plain English for the builder's preview: "the operation status is DONE and
 * tries is more than 2". Fields read as words (`fields.ts` `fieldLabel`), values as written
 * (identifiers bare, other text in quotes, yes/no for booleans). Inside "has an item where",
 * the item's fields read as "its status". Unfinished rows are left out, as in the printed CEL.
 * Pure: no React.
 */
import { unreachable } from "@/shared/lib/unreachable"

import type { ScopeEntry } from "../data-scope"
import { describeSeconds, literalSeconds, UNIT_LABELS } from "../duration"
import type { Condition, DurationSpec, Literal, Operand, Rule } from "./ast"
import { fieldLabel, OPERATORS, operatorOf } from "./fields"
import { patternPreset } from "./patterns"
import { finishedPart } from "./print"

type Label = (path: string) => string
/** A value of a field in the catalog's words ("Restart finished" for `RESTART_FINISHED`), or null. */
type ValueWords = (path: string, literal: Literal) => string | null

const NO_VALUE_WORDS: ValueWords = () => null

function literalWords(literal: Literal): string {
  switch (literal.kind) {
    case "string":
      return /^[A-Za-z0-9_]+$/.test(literal.value) ? literal.value : `“${literal.value}”`
    case "number":
      return literal.text
    case "bool":
      return literal.value ? "yes" : "no"
    default:
      return unreachable(literal)
  }
}

interface OperandWordsInput {
  operand: Operand
  label: Label
  value?: string | null
}

function operandWords({ operand, label, value }: OperandWordsInput): string {
  return operand.kind === "path" ? label(operand.path) : (value ?? literalWords(operand.literal))
}

function listWords(
  values: readonly Literal[],
  named: (l: Literal) => string | null = () => null,
): string {
  const spelled = values.map((v) => named(v) ?? literalWords(v))

  if (spelled.length <= 1) return spelled.join("")

  return `${spelled.slice(0, -1).join(", ")} or ${spelled.at(-1)}`
}

/** A duration in words: "15 minutes", "lockout minutes (parameter) minutes". */
export function durationWords(d: DurationSpec): string {
  switch (d.kind) {
    case "fixed": {
      const seconds = literalSeconds(d.text)

      return seconds === null ? d.text : describeSeconds(seconds)
    }

    case "param":
      return fieldLabel(`params.${d.name}`)
    case "param_unit":
      return `${fieldLabel(`params.${d.name}`)} ${UNIT_LABELS[d.unit]}`
    default:
      return unreachable(d)
  }
}

/** Labels for the fields inside "has an item where": `o.status` → "its status", `o` → "it". */
function itemLabel(variable: string, outer: Label): Label {
  return (path) => {
    if (path === variable) return "it"

    if (path.startsWith(`${variable}.`))
      return `its ${path.slice(variable.length + 1).replace(/[._]/g, " ")}`

    return outer(path)
  }
}

interface RuleWordsInput {
  rule: Rule
  label: Label
  named?: ValueWords
}

function ruleWords({ rule, label, named = NO_VALUE_WORDS }: RuleWordsInput): string {
  const field = label(rule.field)
  const op = OPERATORS[operatorOf(rule)]

  switch (rule.kind) {
    case "compare": {
      const right = rule.right

      if (!right) return `${field} ${op.label} …`

      const value = right.kind === "literal" ? named(rule.field, right.literal) : null

      return `${field} ${op.label} ${operandWords({ operand: right, label, value })}`
    }

    case "in":
      return `${field} ${op.label} ${listWords(rule.values, (v) => named(rule.field, v))}`
    case "exists":
    case "truthy":
      return `${field} ${op.label}`
    case "size": {
      if (op.id === "not_empty" || op.id === "empty") return `${field} ${op.label}`

      const n = rule.n ?? 0

      return `${field} ${op.label.replace("…", String(n)).replace("items", n === 1 ? "item" : "items")}`
    }

    case "member":
      return `${field} ${op.label} ${label(rule.list)}`
    case "items": {
      const inner = rule.where
        ? words({
            condition: rule.where,
            nested: true,
            label: itemLabel(rule.variable, label),
            named,
          })
        : "…"

      return `${field} ${op.label} ${inner}`
    }

    case "matches": {
      const preset = patternPreset(rule.pattern)
      const what = preset
        ? `of ${/^[aeiou]/i.test(preset.label) ? "an" : "a"} ${preset.label}`
        : `“${rule.pattern ?? ""}”`

      return `${field} ${rule.negated ? "does not match" : "matches"} the pattern ${what}`
    }

    case "within": {
      const pct = rule.pct ? operandWords({ operand: rule.pct, label }) : "…"
      const other = rule.other ? operandWords({ operand: rule.other, label }) : "…"

      return `${field} ${rule.negated ? "is not" : "is"} within ${pct}% of ${other}`
    }

    case "time":
      return `${field} ${op.label.replace("…", rule.duration ? durationWords(rule.duration) : "…")}`
    default:
      return unreachable(rule)
  }
}

interface WordsInput {
  condition: Condition
  nested: boolean
  label: Label
  named?: ValueWords
}

function words({ condition, nested, label, named = NO_VALUE_WORDS }: WordsInput): string {
  if (condition.kind !== "group") return ruleWords({ rule: condition, label, named })

  if (condition.items.length === 1 && !condition.negated)
    return words({
      condition: defined(condition.items[0], "condition.items[0]"),
      nested,
      label,
      named,
    })

  const body = condition.items
    .map((c) => words({ condition: c, nested: true, label, named }))
    .join(condition.join === "and" ? " and " : " or ")

  if (condition.negated) return `not (${body})`

  return nested ? `(${body})` : body
}

/** The value-label key of a text or yes/no literal; null for any other literal. */
function labelKey(literal: Literal): string | null {
  if (literal.kind === "string") return literal.value

  return literal.kind === "bool" ? String(literal.value) : null
}

/** A label inside a sentence: "The customer’s mobile number" reads "the customer’s mobile number". */
function inSentence(label: string): string {
  return /^(The|This|Each|Now|Where) /.test(label)
    ? label.charAt(0).toLowerCase() + label.slice(1)
    : label
}

/**
 * The finished part of `condition` in words, or '' when nothing is finished. Given the worded
 * scope (`entities/flow/model/scope-words.ts`), fields read as their labels and values as the
 * catalog's words ("ECC case › Stage is Restart finished").
 */
export function describeCondition(condition: Condition, fields?: readonly ScopeEntry[]): string {
  const finished = finishedPart(condition)

  if (!finished) return ""

  if (!fields) return words({ condition: finished, nested: false, label: fieldLabel })

  const entry = (path: string) => fields.find((f) => f.path === path)
  const label: Label = (path) => inSentence(entry(path)?.label ?? fieldLabel(path))
  const named: ValueWords = (path, literal) => {
    const labels = entry(path)?.valueLabels

    if (!labels) return null

    const key = labelKey(literal)

    return key !== null && labels[key] ? `“${labels[key]}”` : null
  }

  return words({ condition: finished, nested: false, label, named })
}
