import { defined } from "@/shared/lib/defined"
/**
 * CEL text → the condition model (`ast.ts`), for the subset the builder can express. A small
 * recursive-descent parser with CEL's precedence (`?:` < `||` < `&&` < relations < `+` < `!` <
 * member) reads the text into an expression tree (`parseCel`, also used by the value helpers
 * in `pages/draft/model/values`); `toCondition` maps that tree onto rules. Anything outside the subset
 * (other arithmetic, other method calls and macros, ternaries, indexes, other functions, a bare
 * literal) makes the whole text a custom expression, never a lossy model. Pure: no React.
 */
import { isOneOf, lookup } from "@/shared/lib/guards"
import { unreachable } from "@/shared/lib/unreachable"

import { DURATION_UNITS } from "../duration"
import { DURATION_LITERAL } from "../field-values"
import {
  COMPARE_OPS,
  type CompareOp,
  type Condition,
  type DurationSpec,
  type Group,
  type Literal,
  type Operand,
  type Parsed,
  type Rule,
  type TimeOp,
  type WithinRule,
} from "./ast"

type Token =
  | { t: "ident"; v: string }
  | { t: "number"; v: string }
  | { t: "string"; v: string }
  | { t: "op"; v: string }
  | { t: "end" }

/** Thrown for text outside what the parser or the mapping can read; becomes `{ ok: false, reason }`. */
class Custom extends Error {}

const PUNCT = [
  "==",
  "!=",
  ">=",
  "<=",
  "&&",
  "||",
  ">",
  "<",
  "!",
  "(",
  ")",
  "[",
  "]",
  ",",
  ".",
  "-",
  "+",
  "?",
  ":",
]
const ESCAPES = {
  "\\": "\\",
  "'": "'",
  '"': '"',
  n: "\n",
  t: "\t",
  r: "\r",
} satisfies Record<string, string>

/** Tokens of `text`; throws `Custom` on anything outside the subset's lexicon. */
export function tokenize(text: string): Token[] {
  const out: Token[] = []
  let i = 0

  while (i < text.length) {
    const c = defined(text[i], "text[i]")

    if (/\s/.test(c)) {
      i++
      continue
    }

    const ident = /^[A-Za-z_][A-Za-z0-9_]*/.exec(text.slice(i))

    if (ident) {
      const next = text[i + ident[0].length]

      // r'..', b'..' (raw and byte strings) are not in the subset.
      if ((next === "'" || next === '"') && /^[rRbB]+$/.test(ident[0]))
        throw new Custom("raw or byte string")

      out.push({ t: "ident", v: ident[0] })
      i += ident[0].length
      continue
    }

    // No exponents (`1e5`): the builder's number box and printer use plain decimals only.
    const number = /^\d+(?:\.\d+)?/.exec(text.slice(i))

    if (number) {
      if (/[A-Za-z_.]/.test(text[i + number[0].length] ?? ""))
        throw new Custom("number with a suffix")

      out.push({ t: "number", v: number[0] })
      i += number[0].length
      continue
    }

    if (c === "'" || c === '"') {
      if (text.startsWith(c.repeat(3), i)) throw new Custom("triple-quoted string")

      let value = ""
      let j = i + 1

      for (;;) {
        const ch = text[j]

        if (ch === undefined) throw new Custom("unterminated string")

        if (ch === c) break

        if (ch === "\\") {
          const escaped = lookup(ESCAPES, text[j + 1] ?? "")

          if (escaped === undefined) throw new Custom("string escape")

          value += escaped
          j += 2
          continue
        }

        if (ch === "\n") throw new Custom("newline in string")

        value += ch
        j++
      }

      out.push({ t: "string", v: value })
      i = j + 1
      continue
    }

    const punct = PUNCT.find((p) => text.startsWith(p, i))

    if (!punct) throw new Custom(`"${c}" is not in the builder's subset`)

    out.push({ t: "op", v: punct })
    i += punct.length
  }

  out.push({ t: "end" })

  return out
}

/** The parser's own tree, before it is mapped onto rules (or onto value helpers). */
export type Expr =
  | { e: "or" | "and"; items: Expr[] }
  | { e: "cond"; test: Expr; then: Expr; else: Expr }
  | { e: "add"; items: Expr[] }
  | { e: "rel"; op: CompareOp | "in"; left: Expr; right: Expr }
  | { e: "not"; x: Expr }
  | { e: "paren"; x: Expr }
  | { e: "path"; path: string }
  /** A global function: `size(x)`, `has(x)`, `within(a, b, p)`. */
  | { e: "call"; name: string; args: Expr[] }
  /** A method or macro on a receiver: `ctx.list.exists(i, …)`, `ctx.s.matches('…')`. */
  | { e: "method"; target: Expr; name: string; args: Expr[] }
  | { e: "index"; x: Expr; index: Expr }
  /** A field of a result that is not a plain path: `first(ctx.l).id`, `ctx.l[0].id`. */
  | { e: "select"; x: Expr; field: string }
  | { e: "list"; items: Expr[] }
  | { e: "literal"; literal: Literal }
  | { e: "null" }

class Parser {
  private at = 0
  constructor(private readonly tokens: Token[]) {}

  private peek(): Token {
    return defined(this.tokens[this.at], "this.tokens[this.at]")
  }
  private isOp(v: string): boolean {
    const t = this.peek()

    return t.t === "op" && t.v === v
  }
  private take(): Token {
    return defined(this.tokens[this.at++], "this.tokens[this.at++]")
  }
  private expect(v: string): void {
    if (!this.isOp(v)) throw new Custom(`expected "${v}"`)

    this.at++
  }

  whole(): Expr {
    const e = this.ternary()

    if (this.peek().t !== "end") throw new Custom("unexpected text after the condition")

    return e
  }

  private ternary(): Expr {
    const test = this.or()

    if (!this.isOp("?")) return test

    this.at++
    const then = this.ternary()

    this.expect(":")

    return { e: "cond", test, then, else: this.ternary() }
  }

  private or(): Expr {
    const items = [this.and()]

    while (this.isOp("||")) {
      this.at++
      items.push(this.and())
    }

    return items.length === 1 ? defined(items[0], "items[0]") : { e: "or", items }
  }

  private and(): Expr {
    const items = [this.rel()]

    while (this.isOp("&&")) {
      this.at++
      items.push(this.rel())
    }

    return items.length === 1 ? defined(items[0], "items[0]") : { e: "and", items }
  }

  private rel(): Expr {
    const left = this.add()
    const t = this.peek()
    let op: CompareOp | "in" | null = null

    if (t.t === "op" && isOneOf(COMPARE_OPS, t.v)) op = t.v
    else if (t.t === "ident" && t.v === "in") op = "in"

    if (!op) return left

    this.at++
    const right = this.add()
    const after = this.peek()

    if (
      (after.t === "op" && isOneOf(COMPARE_OPS, after.v)) ||
      (after.t === "ident" && after.v === "in")
    )
      throw new Custom("chained comparison")

    return { e: "rel", op, left, right }
  }

  private add(): Expr {
    const items = [this.unary()]

    while (this.isOp("+")) {
      this.at++
      items.push(this.unary())
    }

    return items.length === 1 ? defined(items[0], "items[0]") : { e: "add", items }
  }

  private unary(): Expr {
    if (this.isOp("!")) {
      this.at++

      return { e: "not", x: this.unary() }
    }

    if (this.isOp("-")) {
      this.at++
      const t = this.take()

      if (t.t !== "number") throw new Custom("minus before something other than a number")

      return { e: "literal", literal: { kind: "number", text: `-${t.v}` } }
    }

    return this.member()
  }

  private args(): Expr[] {
    this.expect("(")
    const args: Expr[] = []

    if (!this.isOp(")")) {
      args.push(this.ternary())

      while (this.isOp(",")) {
        this.at++
        args.push(this.ternary())
      }
    }

    this.expect(")")

    return args
  }

  private member(): Expr {
    let x = this.primary()

    for (;;) {
      if (this.isOp(".")) {
        this.at++
        const next = this.take()

        if (next.t !== "ident") throw new Custom("a path segment must be a name")

        if (this.isOp("(")) x = { e: "method", target: x, name: next.v, args: this.args() }
        else if (x.e === "path") x = { e: "path", path: `${x.path}.${next.v}` }
        else x = { e: "select", x, field: next.v }

        continue
      }

      if (this.isOp("[")) {
        this.at++
        const index = this.ternary()

        this.expect("]")
        x = { e: "index", x, index }
        continue
      }

      return x
    }
  }

  private primary(): Expr {
    const t = this.take()

    if (t.t === "number") return { e: "literal", literal: { kind: "number", text: t.v } }

    if (t.t === "string") return { e: "literal", literal: { kind: "string", value: t.v } }

    if (t.t === "op" && t.v === "(") {
      const x = this.ternary()

      this.expect(")")

      return { e: "paren", x }
    }

    if (t.t === "op" && t.v === "[") {
      const items: Expr[] = []

      if (!this.isOp("]")) {
        items.push(this.ternary())

        while (this.isOp(",")) {
          this.at++

          if (this.isOp("]")) break

          items.push(this.ternary())
        }
      }

      this.expect("]")

      return { e: "list", items }
    }

    if (t.t !== "ident") throw new Custom("unexpected symbol")

    if (t.v === "true" || t.v === "false")
      return { e: "literal", literal: { kind: "bool", value: t.v === "true" } }

    if (t.v === "null") return { e: "null" }

    if (t.v === "in") throw new Custom('"in" without a left side')

    if (this.isOp("(")) return { e: "call", name: t.v, args: this.args() }

    return { e: "path", path: t.v }
  }
}

/** The expression tree of `text`, or why it can't be read. */
export function parseCel(text: string): { ok: true; expr: Expr } | { ok: false; reason: string } {
  try {
    return { ok: true, expr: new Parser(tokenize(text)).whole() }
  } catch (error) {
    if (error instanceof Custom) return { ok: false, reason: error.message }

    throw error
  }
}

export function unparen(e: Expr): Expr {
  return e.e === "paren" ? unparen(e.x) : e
}

function operand(e: Expr): Operand {
  const x = unparen(e)

  if (x.e === "path") return { kind: "path", path: x.path }

  if (x.e === "literal") return { kind: "literal", literal: x.literal }

  throw new Custom("the right side is not a value, a field or a parameter")
}

function sizeCall(e: Expr): { fn: "size" | "count"; field: string } | null {
  if (e.e !== "call" || (e.name !== "size" && e.name !== "count") || e.args.length !== 1)
    return null

  const arg = defined(e.args[0], "e.args[0]")

  return arg.e === "path" ? { fn: e.name, field: arg.path } : null
}

function existsCall(e: Expr): string | null {
  if (e.e !== "call" || e.name !== "has" || e.args.length !== 1) return null

  const arg = defined(e.args[0], "e.args[0]")

  return arg.e === "path" ? arg.path : null
}

/** A macro variable: one plain name (`o`, `item`). */
function variableOf(e: Expr | undefined): string | null {
  return e?.e === "path" && !e.path.includes(".") ? e.path : null
}

/** `field.exists(v, …)` / `field.all(v, …)` as an items rule (quantifier any/all), else null. */
function itemsMethod(e: Expr): Rule | null {
  if (e.e !== "method" || (e.name !== "exists" && e.name !== "all") || e.args.length !== 2)
    return null

  if (e.target.e !== "path") return null

  const variable = variableOf(e.args[0])

  if (!variable) throw new Custom("the item needs a plain name")

  const where = toCondition(defined(e.args[1], "e.args[1]"))

  return {
    kind: "items",
    field: e.target.path,
    quantifier: e.name === "all" ? "all" : "any",
    variable,
    where,
  }
}

function matchesMethod(e: Expr): Rule | null {
  if (e.e !== "method" || e.name !== "matches" || e.args.length !== 1 || e.target.e !== "path")
    return null

  const arg = defined(e.args[0], "e.args[0]")

  if (arg.e !== "literal" || arg.literal.kind !== "string")
    throw new Custom("a pattern is written as text")

  return { kind: "matches", field: e.target.path, negated: false, pattern: arg.literal.value }
}

function withinCall(e: Expr): WithinRule | null {
  if (e.e !== "call" || e.name !== "within" || e.args.length !== 3) return null

  const a = defined(e.args[0], "e.args[0]")

  if (a.e !== "path") throw new Custom("within() needs a field first")

  const other = operand(defined(e.args[1], "e.args[1]"))
  const percent = operand(defined(e.args[2], "e.args[2]"))

  if (!numberOrPath(other) || !numberOrPath(percent)) throw new Custom("within() compares numbers")

  return { kind: "within", field: a.path, negated: false, other, pct: percent }
}

function numberOrPath(o: Operand): boolean {
  return o.kind === "path" || o.literal.kind === "number"
}

/** `duration('15m')`, `duration(params.x)`, `duration(string(params.x) + 'm')`. */
export function durationOf(e: Expr): DurationSpec | null {
  if (e.e !== "call" || e.name !== "duration" || e.args.length !== 1) return null

  const arg = defined(e.args[0], "e.args[0]")

  if (
    arg.e === "literal" &&
    arg.literal.kind === "string" &&
    DURATION_LITERAL.test(arg.literal.value)
  )
    return { kind: "fixed", text: arg.literal.value }

  if (arg.e === "path" && /^params\.[A-Za-z_][A-Za-z0-9_]*$/.test(arg.path))
    return { kind: "param", name: arg.path.slice("params.".length) }

  if (arg.e === "add" && arg.items.length === 2) {
    const num = defined(arg.items[0], "arg.items[0]")
    const unit = defined(arg.items[1], "arg.items[1]")
    const inner =
      num.e === "call" && num.name === "string" && num.args.length === 1
        ? defined(num.args[0], "num.args[0]")
        : null

    if (
      inner?.e === "path" &&
      /^params\.[A-Za-z_][A-Za-z0-9_]*$/.test(inner.path) &&
      unit.e === "literal" &&
      unit.literal.kind === "string" &&
      isOneOf(DURATION_UNITS, unit.literal.value)
    )
      return {
        kind: "param_unit",
        name: inner.path.slice("params.".length),
        unit: unit.literal.value,
      }
  }

  return null
}

/** `now op field + d` (ago) or `field op now + d` (ahead), else null. */
function timeRelation(e: Extract<Expr, { e: "rel" }>): Rule | null {
  if (e.op === "in" || e.op === "==" || e.op === "!=") return null

  const right = e.right

  if (right.e !== "add" || right.items.length !== 2 || e.left.e !== "path") return null

  const base = defined(right.items[0], "right.items[0]")
  const offset = defined(right.items[1], "right.items[1]")

  if (base.e !== "path") return null

  const duration = durationOf(offset)

  if (!duration) throw new Custom("a time is offset by a duration")

  const op: TimeOp = e.op

  if (e.left.path === "now" && base.path !== "now")
    return { kind: "time", field: base.path, anchor: "ago", op, duration }

  if (base.path === "now" && e.left.path !== "now")
    return { kind: "time", field: e.left.path, anchor: "ahead", op, duration }

  return null
}

function relation(e: Extract<Expr, { e: "rel" }>): Rule {
  const left = e.left

  if (e.op === "in") {
    if (left.e !== "path") throw new Custom('"is one of" needs a field on the left')

    const right = unparen(e.right)

    if (right.e === "path")
      return { kind: "member", field: left.path, negated: false, list: right.path }

    if (right.e !== "list") throw new Custom('"in" needs a list of values')

    if (right.items.length === 0) throw new Custom("an empty list")

    const values = right.items.map((item) => {
      if (item.e !== "literal") throw new Custom('"is one of" lists only values')

      return item.literal
    })

    return { kind: "in", field: left.path, negated: false, values }
  }

  const size = sizeCall(left)

  if (size) {
    const right = unparen(e.right)

    if (
      right.e !== "literal" ||
      right.literal.kind !== "number" ||
      !/^\d+$/.test(right.literal.text)
    )
      throw new Custom("a size compares with a whole number")

    const n = Number(right.literal.text)

    if (!Number.isSafeInteger(n)) throw new Custom("a number too large to keep exactly")

    return { kind: "size", ...size, op: e.op, n }
  }

  const time = timeRelation(e)

  if (time) return time

  if (left.e !== "path") throw new Custom("a comparison needs a field on the left")

  return { kind: "compare", field: left.path, op: e.op, right: operand(e.right) }
}

/** The condition model of an expression tree; throws `Custom` outside the subset. */
function toCondition(e: Expr): Condition {
  switch (e.e) {
    case "or":
    case "and": {
      // A parenthesized item stays its own group, so printing keeps its parentheses.
      const group: Group = {
        kind: "group",
        join: e.e,
        negated: false,
        items: e.items.map(toCondition),
      }

      return group
    }

    case "paren":
      return toCondition(e.x)
    case "rel":
      return relation(e)
    case "path":
      return { kind: "truthy", field: e.path, negated: false }
    case "call": {
      const field = existsCall(e)

      if (field !== null) return { kind: "exists", field, negated: false }

      const within = withinCall(e)

      if (within) return within

      throw new Custom(`function ${e.name}() is not in the builder's subset`)
    }

    case "method": {
      const rule = itemsMethod(e) ?? matchesMethod(e)

      if (rule) return rule

      throw new Custom(`.${e.name}() is not in the builder's subset`)
    }

    case "not":
      return negation(e.x)
    case "add":
    case "cond":
    case "index":
    case "list":
    case "literal":
    case "null":
    case "select":
      throw new Custom("not a condition")
    default:
      return unreachable(e)
  }
}

function negation(x: Expr): Condition {
  if (x.e === "path") return { kind: "truthy", field: x.path, negated: true }

  const field = existsCall(x)

  if (field !== null) return { kind: "exists", field, negated: true }

  if (x.e === "method") {
    const rule = itemsMethod(x) ?? matchesMethod(x)

    if (rule?.kind === "items" && rule.quantifier === "any") return { ...rule, quantifier: "none" }

    if (rule?.kind === "matches") return { ...rule, negated: true }

    throw new Custom('"not" before something the builder cannot show')
  }

  const within = withinCall(x)

  if (within) return { ...within, negated: true }

  if (x.e === "paren") {
    const inner = unparen(x)

    if (inner.e === "rel" && inner.op === "in") {
      const rule = relation(inner)

      if (rule.kind === "in" || rule.kind === "member") return { ...rule, negated: true }
    }

    const c = toCondition(inner)

    if (c.kind === "group" && !c.negated) return { ...c, negated: true }

    return { kind: "group", join: "and", negated: true, items: [c] }
  }

  throw new Custom('"not" before something the builder cannot show')
}

/** The condition model of an expression tree, or why it is a custom expression. */
export function conditionOf(e: Expr): Parsed {
  try {
    return { ok: true, condition: toCondition(e) }
  } catch (error) {
    if (error instanceof Custom) return { ok: false, reason: error.message }

    throw error
  }
}

/** The model of `text`, or why it is a custom expression. Empty text is "no condition" (custom too). */
export function parseCondition(text: string): Parsed {
  if (text.trim() === "") return { ok: false, reason: "empty" }

  const parsed = parseCel(text)

  return parsed.ok ? conditionOf(parsed.expr) : parsed
}

/** `text` as a plain field path (`ctx.restart.status`), or null (e.g. a BRANCH switch that is custom). */
export function parseFieldPath(text: string): string | null {
  const parsed = parseCel(text)

  return parsed.ok && parsed.expr.e === "path" ? parsed.expr.path : null
}
