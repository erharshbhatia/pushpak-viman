import { defined } from "@/shared/lib/defined"
/**
 * The condition model → CEL text. Deterministic: one spelling per model (single-quoted strings,
 * one space around operators, nested groups in parentheses), so `print(parse(x))` is `x` for
 * text already written that way, and printing a printed model again changes nothing.
 * Unfinished rules (a row still being filled in) are left out: `printCondition` prints only the
 * finished part, and prints '' when nothing is finished. Pure: no React.
 */
import { unreachable } from "@/shared/lib/unreachable"

import { literalSeconds } from "../duration"
import type { Condition, DurationSpec, Group, Literal, Operand, Rule } from "./ast"

/** A literal as CEL text (strings single-quoted and escaped). */
export function printLiteral(literal: Literal): string {
  switch (literal.kind) {
    case "string":
      return `'${literal.value
        .replace(/\\/g, "\\\\")
        .replace(/'/g, "\\'")
        .replace(/\n/g, "\\n")
        .replace(/\t/g, "\\t")
        .replace(/\r/g, "\\r")}'`
    case "number":
      return literal.text
    case "bool":
      return literal.value ? "true" : "false"
    default:
      return unreachable(literal)
  }
}

/** An operand as CEL text: a path as written, a literal printed. */
export function printOperand(operand: Operand): string {
  return operand.kind === "path" ? operand.path : printLiteral(operand.literal)
}

/** A number as the builder accepts it: digits, an optional sign and decimals. */
export const NUMBER_TEXT = /^-?\d+(?:\.\d+)?$/

/** Whether a rule has everything it needs to be printed. */
export function isComplete(rule: Rule): boolean {
  if (rule.field.trim() === "") return false

  switch (rule.kind) {
    case "compare": {
      const right = rule.right

      if (!right) return false

      if (right.kind === "path") return right.path.trim() !== ""

      return right.literal.kind !== "number" || NUMBER_TEXT.test(right.literal.text)
    }

    case "in":
      return (
        rule.values.length > 0 &&
        rule.values.every((v) => v.kind !== "number" || NUMBER_TEXT.test(v.text))
      )
    case "size":
      return rule.n !== null && Number.isInteger(rule.n) && rule.n >= 0
    case "exists":
    case "truthy":
      return true
    case "member":
      return rule.list.trim() !== ""
    case "items":
      return rule.variable !== "" && rule.where !== null && conditionComplete(rule.where)
    case "matches":
      return rule.pattern !== null && rule.pattern !== ""
    case "within":
      return operandComplete(rule.other) && operandComplete(rule.pct)
    case "time":
      return rule.duration !== null && durationComplete(rule.duration)
    default:
      return unreachable(rule)
  }
}

function operandComplete(operand: Operand | null): boolean {
  if (!operand) return false

  if (operand.kind === "path") return operand.path.trim() !== ""

  return operand.literal.kind === "number" && NUMBER_TEXT.test(operand.literal.text)
}

function durationComplete(d: DurationSpec): boolean {
  if (d.kind === "fixed") return (literalSeconds(d.text) ?? 0) > 0

  return d.name.trim() !== ""
}

/** Every rule of `condition` is complete, and it has at least one. */
export function conditionComplete(condition: Condition): boolean {
  if (condition.kind !== "group") return isComplete(condition)

  return condition.items.length > 0 && condition.items.every(conditionComplete)
}

/** A duration as CEL text (`duration('15m')`, `duration(params.x)`, …). */
export function printDuration(d: DurationSpec): string {
  switch (d.kind) {
    case "fixed":
      return `duration(${printLiteral({ kind: "string", value: d.text })})`
    case "param":
      return `duration(params.${d.name})`
    case "param_unit":
      return `duration(string(params.${d.name}) + '${d.unit}')`
    default:
      return unreachable(d)
  }
}

function printRule(rule: Rule): string {
  switch (rule.kind) {
    case "compare":
      return `${rule.field} ${rule.op} ${rule.right ? printOperand(rule.right) : ""}`
    case "in": {
      const text = `${rule.field} in [${rule.values.map(printLiteral).join(", ")}]`

      return rule.negated ? `!(${text})` : text
    }

    case "exists":
      return `${rule.negated ? "!" : ""}has(${rule.field})`
    case "truthy":
      return `${rule.negated ? "!" : ""}${rule.field}`
    case "size":
      return `${rule.fn}(${rule.field}) ${rule.op} ${rule.n ?? ""}`
    case "member": {
      const text = `${rule.field} in ${rule.list}`

      return rule.negated ? `!(${text})` : text
    }

    case "items": {
      const where = rule.where ? printNode(rule.where, false) : ""
      const macro = rule.quantifier === "all" ? "all" : "exists"

      return `${rule.quantifier === "none" ? "!" : ""}${rule.field}.${macro}(${rule.variable}, ${where})`
    }

    case "matches":
      return `${rule.negated ? "!" : ""}${rule.field}.matches(${printLiteral({ kind: "string", value: rule.pattern ?? "" })})`
    case "within": {
      const args = [
        rule.field,
        rule.other ? printOperand(rule.other) : "",
        rule.pct ? printOperand(rule.pct) : "",
      ]

      return `${rule.negated ? "!" : ""}within(${args.join(", ")})`
    }

    case "time": {
      const d = rule.duration ? printDuration(rule.duration) : ""

      return rule.anchor === "ago"
        ? `now ${rule.op} ${rule.field} + ${d}`
        : `${rule.field} ${rule.op} now + ${d}`
    }

    default:
      return unreachable(rule)
  }
}

/** The finished part of `condition` (unfinished rules and emptied groups dropped), or null. */
export function finishedPart(condition: Condition): Condition | null {
  if (condition.kind !== "group") return isComplete(condition) ? condition : null

  const items = condition.items.flatMap((item) => {
    const finished = finishedPart(item)

    return finished === null ? [] : [finished]
  })

  return items.length === 0 ? null : { ...condition, items }
}

function printGroup(group: Group, nested: boolean): string {
  if (group.items.length === 1 && !group.negated)
    return printNode(defined(group.items[0], "group.items[0]"), nested)

  const joiner = group.join === "and" ? " && " : " || "
  const body = group.items.map((c) => printNode(c, true)).join(joiner)

  if (group.negated) return `!(${body})`

  return nested ? `(${body})` : body
}

function printNode(condition: Condition, nested: boolean): string {
  return condition.kind === "group" ? printGroup(condition, nested) : printRule(condition)
}

/** CEL text of the finished part of `condition` ('' when nothing is finished). */
export function printCondition(condition: Condition): string {
  const finished = finishedPart(condition)

  return finished ? printNode(finished, false) : ""
}
