/**
 * Value helpers: the list, number and choice formulas authors
 * would otherwise write in CEL, as a typed model with a reader and a printer:
 *
 * | Helper                                     | CEL it reads and writes                                   |
 * | ------------------------------------------ | --------------------------------------------------------- |
 * | first / last item of [list] (where …, sorted by …) (→ field) | `L[0]`, `first(L)`, `last(L)`, `L.filter(i, c)[0]`, `last(sort_by(L.filter(i, c), 'f')).x` |
 * | items of [list] not already in [list]      | `L.filter(i, !(i in M))`                                  |
 * | [list] without [value]                     | `L.filter(i, i != x)`                                     |
 * | add [value] to [list]                      | `L + [x]`                                                 |
 * | number of items in [list]                  | `size(L)`, `count(L)`                                     |
 * | convert [field] to number / decimal / text | `int(x)`, `double(x)`, `string(x)`                        |
 * | [number] plus [n]                          | `ctx.n + 1`                                               |
 * | if [condition] then [value] else [value]   | `c ? a : b` (the condition from the condition builder)    |
 *
 * `readHelper` returns a model only when printing it gives the identical text, so a stored
 * value opens as a helper without ever being rewritten. Pure: no React.
 */
import type { Condition, Literal } from "@/entities/flow"
import {
  conditionOf,
  parseCel,
  unparen,
  type Expr,
  conditionComplete,
  printCondition,
  printLiteral,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { unreachable } from "@/shared/lib/unreachable"

/** A value a helper takes: a field, a literal, `null`, or `UNKNOWN` ("nothing"). */
export type HelperOperand =
  | { kind: "path"; path: string }
  | { kind: "literal"; literal: Literal }
  | { kind: "null" }
  | { kind: "unknown" }

/** First or last item of a list, optionally filtered, sorted and narrowed to a field. */
export interface PickHelper {
  kind: "pick"
  which: "first" | "last"
  list: string
  /** Only the items where this holds (`L.filter(variable, condition)`). */
  where: { variable: string; condition: Condition | null } | null
  /** Sorted ascending by this field of the item first (`sort_by(…, 'field')`). */
  sortBy: string | null
  /** `index` writes `L[0]`; `fn` writes `first(L)` (the engine's, `UNKNOWN` on an empty list). */
  spelling: "index" | "fn"
  /** A field of the picked item (`.account_id`), or null for the item itself. */
  field: string | null
}

/** The items of `list` not already in `other`. */
export interface ExceptHelper {
  kind: "except"
  list: string
  other: string
  variable: string
}

/** `list` without `item`. */
export interface WithoutHelper {
  kind: "without"
  list: string
  item: HelperOperand | null
  variable: string
}

/** `list` with `item` added at the end. */
export interface AppendHelper {
  kind: "append"
  list: string
  item: HelperOperand | null
}

/** The number of items in `list` (`size` or `count`). */
export interface CountHelper {
  kind: "count"
  list: string
  fn: "size" | "count"
}

/** `field` converted to a whole number, a decimal or text. */
export interface ConvertHelper {
  kind: "convert"
  to: "int" | "double" | "string"
  field: string
}

/** The number in `field` plus `n`. */
export interface PlusHelper {
  kind: "plus"
  field: string
  /** The number added, as written (`1`, `0.5`). */
  n: string
}

/** `condition ? then : else`, each branch a value or another if/then/else. */
export interface IfElseHelper {
  kind: "ifelse"
  condition: Condition | null
  then: Branch | null
  else: Branch | null
}

/** A branch of if/then/else: a value, or another if/then/else (written in parentheses). */
export type Branch = HelperOperand | IfElseHelper

/** Any value helper the Helper mode shows. */
export type Helper =
  | PickHelper
  | ExceptHelper
  | WithoutHelper
  | AppendHelper
  | CountHelper
  | ConvertHelper
  | PlusHelper
  | IfElseHelper

/** A helper picker entry: a helper's kind, or `last` (a pick with `which: 'last'`). */
export type HelperKind = Helper["kind"] | "last"

/** What the helper picker offers, in this order. */
export const HELPER_KINDS = [
  "pick",
  "last",
  "except",
  "without",
  "append",
  "count",
  "convert",
  "plus",
  "ifelse",
] as const satisfies readonly HelperKind[]

/** The helper picker's words for each entry. */
export const HELPER_LABELS = {
  pick: "first item of a list",
  last: "last item of a list",
  except: "items of a list not already in another list",
  without: "a list without a value",
  append: "add a value to a list",
  count: "number of items in a list",
  convert: "convert to a number or text",
  plus: "a number plus an amount",
  ifelse: "if … then … else …",
} as const satisfies Record<HelperKind, string>

/** What "convert" offers, in this order. */
export const CONVERT_TARGETS = [
  "int",
  "double",
  "string",
] as const satisfies readonly ConvertHelper["to"][]

/** The words for each conversion target. */
export const CONVERT_LABELS = {
  int: "a whole number",
  double: "a decimal number",
  string: "text",
} as const satisfies Record<ConvertHelper["to"], string>

/** The default name of the item inside `filter` (`L.filter(item, …)`). */
export const ITEM = "item"

/** An if/then/else with every blank empty. */
export function emptyIfElse(): IfElseHelper {
  return { kind: "ifelse", condition: null, then: null, else: null }
}

/** A helper of `kind` with every blank empty, as the picker starts it. */
export function emptyHelper(kind: HelperKind): Helper {
  switch (kind) {
    case "pick":
    case "last":
      return {
        kind: "pick",
        which: kind === "last" ? "last" : "first",
        list: "",
        where: null,
        sortBy: null,
        spelling: kind === "last" ? "fn" : "index",
        field: null,
      }
    case "except":
      return { kind: "except", list: "", other: "", variable: ITEM }
    case "without":
      return { kind: "without", list: "", item: null, variable: ITEM }
    case "append":
      return { kind: "append", list: "", item: null }
    case "count":
      return { kind: "count", list: "", fn: "size" }
    case "convert":
      return { kind: "convert", to: "int", field: "" }
    case "plus":
      return { kind: "plus", field: "", n: "1" }
    case "ifelse":
      return emptyIfElse()
    default:
      return unreachable(kind)
  }
}

/** The picker entry a helper shows under. */
export function helperKindOf(helper: Helper): HelperKind {
  return helper.kind === "pick" && helper.which === "last" ? "last" : helper.kind
}

// --- printing ----------------------------------------------------------------------------

const NUMBER = /^-?\d+(?:\.\d+)?$/
const PATH = /^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$/
const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/

/** CEL text of a helper's value. */
export function printOperandValue(operand: HelperOperand): string {
  switch (operand.kind) {
    case "path":
      return operand.path
    case "literal":
      return printLiteral(operand.literal)
    case "null":
      return "null"
    case "unknown":
      return "UNKNOWN"
    default:
      return unreachable(operand)
  }
}

function operandComplete(operand: HelperOperand | null): boolean {
  if (!operand) return false

  if (operand.kind === "path") return PATH.test(operand.path)

  if (operand.kind === "literal")
    return operand.literal.kind !== "number" || NUMBER.test(operand.literal.text)

  return true
}

function branchComplete(branch: Branch | null): boolean {
  if (!branch) return false

  return branch.kind === "ifelse" ? helperComplete(branch) : operandComplete(branch)
}

/** Whether every blank of `helper` is filled (only then is it printed and saved). */
export function helperComplete(helper: Helper): boolean {
  switch (helper.kind) {
    case "pick":
      return (
        PATH.test(helper.list) &&
        (helper.where === null ||
          (helper.where.condition !== null && conditionComplete(helper.where.condition))) &&
        (helper.sortBy === null || NAME.test(helper.sortBy)) &&
        (helper.field === null || PATH.test(helper.field))
      )
    case "except":
      return PATH.test(helper.list) && PATH.test(helper.other)
    case "without":
    case "append":
      return PATH.test(helper.list) && operandComplete(helper.item)
    case "count":
      return PATH.test(helper.list)
    case "convert":
      return PATH.test(helper.field)
    case "plus":
      return PATH.test(helper.field) && NUMBER.test(helper.n)
    case "ifelse":
      return (
        helper.condition !== null &&
        conditionComplete(helper.condition) &&
        branchComplete(helper.then) &&
        branchComplete(helper.else)
      )
    default:
      return unreachable(helper)
  }
}

/** `last(…)`, `…[0]` or `first(…)` around the list text `base`. */
function pickedText(helper: PickHelper, base: string): string {
  if (helper.which === "last") return `last(${base})`

  return helper.spelling === "index" ? `${base}[0]` : `first(${base})`
}

function printBranch(branch: Branch): string {
  return branch.kind === "ifelse" ? `(${printHelper(branch)})` : printOperandValue(branch)
}

/** CEL text of a complete helper ('' while a blank is empty). */
export function printHelper(helper: Helper): string {
  if (!helperComplete(helper)) return ""

  switch (helper.kind) {
    case "pick": {
      let base = helper.list

      if (helper.where)
        base = `${base}.filter(${helper.where.variable}, ${printCondition(defined(helper.where.condition, "helper.where.condition"))})`

      if (helper.sortBy) base = `sort_by(${base}, '${helper.sortBy}')`

      const picked = pickedText(helper, base)

      return helper.field ? `${picked}.${helper.field}` : picked
    }

    case "except":
      return `${helper.list}.filter(${helper.variable}, !(${helper.variable} in ${helper.other}))`
    case "without":
      return `${helper.list}.filter(${helper.variable}, ${helper.variable} != ${printOperandValue(defined(helper.item, "helper.item"))})`
    case "append":
      return `${helper.list} + [${printOperandValue(defined(helper.item, "helper.item"))}]`
    case "count":
      return `${helper.fn}(${helper.list})`
    case "convert":
      return `${helper.to}(${helper.field})`
    case "plus":
      return `${helper.field} + ${helper.n}`
    case "ifelse":
      return `${printCondition(defined(helper.condition, "helper.condition"))} ? ${printBranch(defined(helper.then, "helper.then"))} : ${printBranch(defined(helper.else, "helper.else"))}`
    default:
      return unreachable(helper)
  }
}

// --- reading -----------------------------------------------------------------------------

class NotHelper extends Error {}

function path(e: Expr | undefined): string {
  if (e?.e !== "path") throw new NotHelper()

  return e.path
}

function variable(e: Expr | undefined): string {
  const name = path(e)

  if (!NAME.test(name)) throw new NotHelper()

  return name
}

function operandOf(e: Expr): HelperOperand {
  const x = unparen(e)

  if (x.e === "path")
    return x.path === "UNKNOWN" ? { kind: "unknown" } : { kind: "path", path: x.path }

  if (x.e === "literal") return { kind: "literal", literal: x.literal }

  if (x.e === "null") return { kind: "null" }

  throw new NotHelper()
}

function conditionFrom(e: Expr): Condition {
  const parsed = conditionOf(e)

  if (!parsed.ok) throw new NotHelper()

  return parsed.condition
}

/** `first(…)`, `last(…)`, `…[0]` around a list, an optional filter and sort. */
function pick(e: Expr): PickHelper {
  let field: string | null = null
  let x = e
  const fields: string[] = []

  while (x.e === "select") {
    fields.unshift(x.field)
    x = x.x
  }

  if (fields.length > 0) field = fields.join(".")

  let which: PickHelper["which"]
  let spelling: PickHelper["spelling"]
  let base: Expr

  if (x.e === "index") {
    if (
      x.index.e !== "literal" ||
      x.index.literal.kind !== "number" ||
      x.index.literal.text !== "0"
    )
      throw new NotHelper()

    ;[which, spelling, base] = ["first", "index", x.x]
  } else if (x.e === "call" && (x.name === "first" || x.name === "last") && x.args.length === 1) {
    ;[which, spelling, base] = [x.name, "fn", defined(x.args[0], "x.args[0]")]
  } else {
    throw new NotHelper()
  }

  let sortBy: string | null = null

  if (base.e === "call" && base.name === "sort_by" && base.args.length === 2) {
    const by = defined(base.args[1], "base.args[1]")

    if (by.e !== "literal" || by.literal.kind !== "string") throw new NotHelper()

    sortBy = by.literal.value
    base = defined(base.args[0], "base.args[0]")
  }

  let where: PickHelper["where"] = null

  if (base.e === "method" && base.name === "filter" && base.args.length === 2) {
    where = {
      variable: variable(base.args[0]),
      condition: conditionFrom(defined(base.args[1], "base.args[1]")),
    }
    base = base.target
  }

  return { kind: "pick", which, list: path(base), where, sortBy, spelling, field }
}

function filter(e: Extract<Expr, { e: "method" }>): Helper {
  const list = path(e.target)
  const v = variable(e.args[0])
  const body = defined(e.args[1], "e.args[1]")

  if (body.e === "not") {
    const inner = unparen(body.x)

    if (inner.e === "rel" && inner.op === "in" && path(inner.left) === v)
      return { kind: "except", list, other: path(unparen(inner.right)), variable: v }
  }

  if (body.e === "rel" && body.op === "!=" && path(body.left) === v)
    return { kind: "without", list, item: operandOf(body.right), variable: v }

  throw new NotHelper()
}

function branchOf(e: Expr): Branch {
  const x = unparen(e)

  return x.e === "cond" ? ifElse(x) : operandOf(x)
}

function ifElse(e: Extract<Expr, { e: "cond" }>): IfElseHelper {
  return {
    kind: "ifelse",
    condition: conditionFrom(e.test),
    then: branchOf(e.then),
    else: branchOf(e.else),
  }
}

function helperOf(e: Expr): Helper {
  switch (e.e) {
    case "cond":
      return ifElse(e)
    case "add": {
      const [a, b] = e.items

      if (e.items.length !== 2 || a === undefined || b === undefined) throw new NotHelper()

      if (b.e === "list" && b.items.length === 1)
        return { kind: "append", list: path(a), item: operandOf(defined(b.items[0], "b.items[0]")) }

      if (b.e === "literal" && b.literal.kind === "number")
        return { kind: "plus", field: path(a), n: b.literal.text }

      throw new NotHelper()
    }

    case "call":
      if ((e.name === "size" || e.name === "count") && e.args.length === 1)
        return { kind: "count", list: path(e.args[0]), fn: e.name }

      if ((e.name === "int" || e.name === "double" || e.name === "string") && e.args.length === 1)
        return { kind: "convert", to: e.name, field: path(e.args[0]) }

      return pick(e)
    case "method":
      if (e.name === "filter" && e.args.length === 2) return filter(e)

      throw new NotHelper()
    case "and":
    case "index":
    case "list":
    case "literal":
    case "not":
    case "null":
    case "or":
    case "paren":
    case "path":
    case "rel":
    case "select":
      return pick(e)
    default:
      return unreachable(e)
  }
}

/**
 * The helper `source` is, or null. Only when printing the model gives `source` back exactly,
 * so opening a stored value as a helper never rewrites it.
 */
export function readHelper(source: string): Helper | null {
  const parsed = parseCel(source)

  if (!parsed.ok) return null

  try {
    const helper = helperOf(parsed.expr)

    return printHelper(helper) === source ? helper : null
  } catch (error) {
    if (error instanceof NotHelper) return null

    throw error
  }
}
