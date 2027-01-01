import { defined } from "@/shared/lib/defined"
/**
 * Field types → what the builder offers: the operators of a type, its values (an `enum[...]`
 * type's members; yes/no for `bool`), how a typed value becomes a literal, and plain labels for
 * fields. Types come from the data scope (`entities/flow/model/data-scope.ts`: context slots, the
 * fields of catalog and local types, params, inputs, built-ins). Pure: no React.
 */
import { unreachable } from "@/shared/lib/unreachable"

import type { ScopeEntry } from "../data-scope"
import {
  COMPARE_OPS,
  type CompareOp,
  type Condition,
  type ItemsRule,
  type Literal,
  type Rule,
  type TimeOp,
} from "./ast"

/** How the builder treats a field's type. */
export type TypeKind =
  | "enum"
  | "bool"
  | "number"
  | "string"
  | "time"
  | "list"
  | "object"
  | "unknown"

const NUMBER_TYPES = new Set(["int", "decimal", "float", "double", "number", "uint"])
const TIME_TYPES = new Set(["date", "datetime", "timestamp", "duration"])

/** How the builder treats a declared type (`int` → number, `enum[...]` → enum, …). */
export function typeKind(type: string | null | undefined): TypeKind {
  const t = (type ?? "").trim()

  if (t === "") return "unknown"

  if (/^enum\s*\[/.test(t)) return "enum"

  if (t === "bool" || t === "boolean") return "bool"

  if (NUMBER_TYPES.has(t)) return "number"

  if (t === "string" || t === "text") return "string"

  if (TIME_TYPES.has(t)) return "time"

  if (t === "list" || t.startsWith("list<") || t.startsWith("list[")) return "list"

  return "object"
}

/** The members of an `enum[A, B]` type, else null. */
export function enumValues(type: string | null | undefined): string[] | null {
  const m = /^enum\s*\[(.*)\]$/s.exec((type ?? "").trim())

  if (!m) return null

  return defined(m[1], "m[1]")
    .split(",")
    .flatMap((v) => {
      const member = v.trim().replace(/^['"]|['"]$/g, "")

      return member === "" ? [] : [member]
    })
}

/** The values a switch on this type can take, when they are a fixed set (enum members; true/false). */
export function fixedValues(type: string | null | undefined): string[] | null {
  if (typeKind(type) === "bool") return ["true", "false"]

  return enumValues(type)
}

/** The scope entry for `path`, if the data scope knows it. */
export function fieldEntry(fields: readonly ScopeEntry[], path: string): ScopeEntry | null {
  return fields.find((f) => f.path === path) ?? null
}

/** The declared type of `path` in the data scope, or null when unknown. */
export function fieldType(fields: readonly ScopeEntry[], path: string): string | null {
  return fieldEntry(fields, path)?.type ?? null
}

/** A short description of a type for pickers: `one of 5 values`, `yes/no`, `number`, … */
export function typeHint(type: string | null | undefined): string {
  const kind = typeKind(type)

  switch (kind) {
    case "enum":
      return `one of ${enumValues(type)?.length ?? 0} values`
    case "bool":
      return "yes/no"
    case "number":
      return "number"
    case "string":
      return "text"
    case "time":
      return type ?? "time"
    case "list":
      return "list"
    case "object":
      return type ?? "record"
    case "unknown":
      return "type not declared"
    default:
      return unreachable(kind)
  }
}

/** A field in words: `ctx.restart.status` → "the restart status", `ctx.tries` → "tries". */
export function fieldLabel(path: string): string {
  const [root, ...rest] = path.split(".")

  if (root === "ctx") return rest.length > 1 ? `the ${segmentWords(rest)}` : segmentWords(rest)

  if (root === "params") return `${segmentWords(rest)} (parameter)`

  if (root === "input") return `input ${segmentWords(rest)}`

  return segmentWords(path.split("."))
}

function segmentWords(segments: string[]): string {
  return segments.map((s) => s.replace(/_/g, " ")).join(" ")
}

// --- operators -------------------------------------------------------------------------

/** What the operator dropdown offers; each maps onto one rule shape. */
export type OperatorId =
  | "eq"
  | "ne"
  | "gt"
  | "ge"
  | "lt"
  | "le"
  | "in"
  | "not_in"
  | "exists"
  | "not_exists"
  | "is_true"
  | "is_false"
  | "not_empty"
  | "empty"
  | "size_eq"
  | "size_ne"
  | "size_gt"
  | "size_ge"
  | "size_lt"
  | "size_le"
  | "in_list"
  | "not_in_list"
  | "any_item"
  | "no_item"
  | "all_items"
  | "matches"
  | "not_matches"
  | "within"
  | "not_within"
  | "ago_lt"
  | "ago_le"
  | "ago_gt"
  | "ago_ge"
  | "ahead_lt"
  | "ahead_le"
  | "ahead_gt"
  | "ahead_ge"

/** One entry of the operator dropdown: its label and what its value cell holds. */
export interface OperatorInfo {
  id: OperatorId
  /** In the dropdown and in the plain-English preview. */
  label: string
  /** What the value cell holds. */
  takes:
    | "value"
    | "values"
    | "count"
    | "nothing"
    | "list"
    | "items"
    | "pattern"
    | "within"
    | "duration"
}

/** Every operator the builder offers, by id. */
export const OPERATORS = {
  eq: { id: "eq", label: "is", takes: "value" },
  ne: { id: "ne", label: "is not", takes: "value" },
  gt: { id: "gt", label: "is more than", takes: "value" },
  ge: { id: "ge", label: "is at least", takes: "value" },
  lt: { id: "lt", label: "is less than", takes: "value" },
  le: { id: "le", label: "is at most", takes: "value" },
  in: { id: "in", label: "is one of", takes: "values" },
  not_in: { id: "not_in", label: "is not one of", takes: "values" },
  exists: { id: "exists", label: "exists", takes: "nothing" },
  not_exists: { id: "not_exists", label: "does not exist", takes: "nothing" },
  is_true: { id: "is_true", label: "is yes", takes: "nothing" },
  is_false: { id: "is_false", label: "is no", takes: "nothing" },
  not_empty: { id: "not_empty", label: "is not empty", takes: "nothing" },
  empty: { id: "empty", label: "is empty", takes: "nothing" },
  size_eq: { id: "size_eq", label: "has exactly … items", takes: "count" },
  size_ne: { id: "size_ne", label: "does not have exactly … items", takes: "count" },
  size_gt: { id: "size_gt", label: "has more than … items", takes: "count" },
  size_ge: { id: "size_ge", label: "has at least … items", takes: "count" },
  size_lt: { id: "size_lt", label: "has fewer than … items", takes: "count" },
  size_le: { id: "size_le", label: "has at most … items", takes: "count" },
  in_list: { id: "in_list", label: "is in the list", takes: "list" },
  not_in_list: { id: "not_in_list", label: "is not in the list", takes: "list" },
  any_item: { id: "any_item", label: "has an item where", takes: "items" },
  no_item: { id: "no_item", label: "has no item where", takes: "items" },
  all_items: { id: "all_items", label: "has only items where", takes: "items" },
  matches: { id: "matches", label: "matches the pattern", takes: "pattern" },
  not_matches: { id: "not_matches", label: "does not match the pattern", takes: "pattern" },
  within: { id: "within", label: "is within …% of", takes: "within" },
  not_within: { id: "not_within", label: "is not within …% of", takes: "within" },
  ago_lt: { id: "ago_lt", label: "is less than … ago", takes: "duration" },
  ago_le: { id: "ago_le", label: "is at most … ago", takes: "duration" },
  ago_gt: { id: "ago_gt", label: "is more than … ago", takes: "duration" },
  ago_ge: { id: "ago_ge", label: "is at least … ago", takes: "duration" },
  ahead_lt: { id: "ahead_lt", label: "is less than … from now", takes: "duration" },
  ahead_le: { id: "ahead_le", label: "is at most … from now", takes: "duration" },
  ahead_gt: { id: "ahead_gt", label: "is more than … from now", takes: "duration" },
  ahead_ge: { id: "ahead_ge", label: "is at least … from now", takes: "duration" },
} satisfies Record<OperatorId, OperatorInfo>

const ORDER: readonly OperatorId[] = ["eq", "ne", "gt", "ge", "lt", "le"]
const SIZE: readonly OperatorId[] = [
  "not_empty",
  "empty",
  "size_eq",
  "size_ne",
  "size_gt",
  "size_ge",
  "size_lt",
  "size_le",
]
const PRESENCE: readonly OperatorId[] = ["exists", "not_exists"]
const MEMBER: readonly OperatorId[] = ["in_list", "not_in_list"]
const ITEMS: readonly OperatorId[] = ["any_item", "no_item", "all_items"]
const PATTERN: readonly OperatorId[] = ["matches", "not_matches"]
const WITHIN: readonly OperatorId[] = ["within", "not_within"]
// The other four time offsets (at most / more than) are read and kept, not offered.
const TIME_OFFSET: readonly OperatorId[] = ["ago_lt", "ago_ge", "ahead_lt", "ahead_ge"]

const BY_KIND = {
  enum: ["eq", "ne", "in", "not_in", ...MEMBER, ...PRESENCE],
  string: ["eq", "ne", "in", "not_in", ...PATTERN, ...MEMBER, ...PRESENCE],
  number: [...ORDER, "in", "not_in", ...WITHIN, ...MEMBER, ...PRESENCE],
  time: [...ORDER, ...TIME_OFFSET, ...PRESENCE],
  bool: ["is_true", "is_false", "eq", "ne", ...PRESENCE],
  list: [...SIZE, ...ITEMS, ...PRESENCE],
  object: PRESENCE,
  unknown: [
    ...ORDER,
    "in",
    "not_in",
    "is_true",
    "is_false",
    ...SIZE,
    ...ITEMS,
    ...PATTERN,
    ...MEMBER,
    ...WITHIN,
    ...TIME_OFFSET,
    ...PRESENCE,
  ],
} satisfies Record<TypeKind, readonly OperatorId[]>

interface OperatorsForInput {
  type: string | null | undefined
  current?: OperatorId
  path?: string
}

/**
 * The operators for a field of this type, plus `current` if the rule already uses another.
 * Given the field's `path`, presence is offered only for a selection (`has(ctx.x)`): CEL's
 * `has()` can't take a bare name such as `now` or `result`.
 */
export function operatorsFor({ type, current, path }: OperatorsForInput): OperatorId[] {
  const bare = path !== undefined && !path.includes(".")
  const ops = BY_KIND[typeKind(type)].filter(
    (o) => !(bare && (o === "exists" || o === "not_exists")),
  )

  if (current && !ops.includes(current)) ops.push(current)

  return ops
}

/** The operator a new row on a field of this type starts with. */
export function defaultOperator(type: string | null | undefined): OperatorId {
  return defined(BY_KIND[typeKind(type)][0], "BY_KIND[typeKind(type)][0]")
}

const COMPARE_ID = {
  "==": "eq",
  "!=": "ne",
  ">": "gt",
  ">=": "ge",
  "<": "lt",
  "<=": "le",
} satisfies Record<CompareOp, OperatorId>
const SIZE_ID = {
  "==": "size_eq",
  "!=": "size_ne",
  ">": "size_gt",
  ">=": "size_ge",
  "<": "size_lt",
  "<=": "size_le",
} satisfies Record<CompareOp, OperatorId>
const ITEMS_ID = {
  any: "any_item",
  none: "no_item",
  all: "all_items",
} satisfies Record<ItemsRule["quantifier"], OperatorId>
const QUANTIFIER_OF = {
  any_item: "any",
  no_item: "none",
  all_items: "all",
} satisfies Record<"any_item" | "no_item" | "all_items", ItemsRule["quantifier"]>

/** The dropdown operator a rule shows as. */
export function operatorOf(rule: Rule): OperatorId {
  switch (rule.kind) {
    case "compare":
      return COMPARE_ID[rule.op]
    case "in":
      return rule.negated ? "not_in" : "in"
    case "exists":
      return rule.negated ? "not_exists" : "exists"
    case "truthy":
      return rule.negated ? "is_false" : "is_true"
    case "size":
      if (rule.op === ">" && rule.n === 0) return "not_empty"

      if (rule.op === "==" && rule.n === 0) return "empty"

      return SIZE_ID[rule.op]
    case "member":
      return rule.negated ? "not_in_list" : "in_list"
    case "items":
      return ITEMS_ID[rule.quantifier]
    case "matches":
      return rule.negated ? "not_matches" : "matches"
    case "within":
      return rule.negated ? "not_within" : "within"
    case "time":
      return `${rule.anchor}_${TIME_SUFFIX[rule.op]}`
    default:
      return unreachable(rule)
  }
}

const TIME_SUFFIX = {
  "<": "lt",
  "<=": "le",
  ">": "gt",
  ">=": "ge",
} satisfies Record<TimeOp, "lt" | "le" | "gt" | "ge">

/** The default name of the item inside "has an item where" (`ctx.orders.exists(item, …)`). */
export const ITEM_VARIABLE = "item"

function compareOpOf(id: OperatorId): CompareOp | null {
  return COMPARE_OPS.find((op) => COMPARE_ID[op] === id) ?? null
}

function sizeOpOf(id: OperatorId): CompareOp | null {
  return COMPARE_OPS.find((op) => SIZE_ID[op] === id) ?? null
}

type TimeOperatorId =
  | "ago_lt"
  | "ago_le"
  | "ago_gt"
  | "ago_ge"
  | "ahead_lt"
  | "ahead_le"
  | "ahead_gt"
  | "ahead_ge"

/** What a time-offset operator writes: the side `now` sits on, and the comparison. */
interface TimeOperator {
  anchor: "ago" | "ahead"
  op: TimeOp
}

const TIME_OPERATORS = {
  ago_lt: { anchor: "ago", op: "<" },
  ago_le: { anchor: "ago", op: "<=" },
  ago_gt: { anchor: "ago", op: ">" },
  ago_ge: { anchor: "ago", op: ">=" },
  ahead_lt: { anchor: "ahead", op: "<" },
  ahead_le: { anchor: "ahead", op: "<=" },
  ahead_gt: { anchor: "ahead", op: ">" },
  ahead_ge: { anchor: "ahead", op: ">=" },
} satisfies Record<TimeOperatorId, TimeOperator>

/** `rule` with operator `id`, keeping its field and whatever value still fits. */
export function withOperator(rule: Rule, id: OperatorId): Rule {
  const field = rule.field
  const compare = compareOpOf(id)

  if (compare)
    return {
      kind: "compare",
      field,
      op: compare,
      right: rule.kind === "compare" ? rule.right : null,
    }

  switch (id) {
    case "in":
    case "not_in":
      return {
        kind: "in",
        field,
        negated: id === "not_in",
        values: rule.kind === "in" ? rule.values : [],
      }
    case "exists":
    case "not_exists":
      return { kind: "exists", field, negated: id === "not_exists" }
    case "is_true":
    case "is_false":
      return { kind: "truthy", field, negated: id === "is_false" }
    case "in_list":
    case "not_in_list":
      return {
        kind: "member",
        field,
        negated: id === "not_in_list",
        list: rule.kind === "member" ? rule.list : "",
      }
    case "any_item":
    case "no_item":
    case "all_items":
      return {
        kind: "items",
        field,
        quantifier: QUANTIFIER_OF[id],
        variable: rule.kind === "items" ? rule.variable : ITEM_VARIABLE,
        where: rule.kind === "items" ? rule.where : null,
      }
    case "matches":
    case "not_matches":
      return {
        kind: "matches",
        field,
        negated: id === "not_matches",
        pattern: rule.kind === "matches" ? rule.pattern : null,
      }
    case "within":
    case "not_within":
      return {
        kind: "within",
        field,
        negated: id === "not_within",
        other: rule.kind === "within" ? rule.other : null,
        pct: rule.kind === "within" ? rule.pct : null,
      }
    case "ago_lt":
    case "ago_le":
    case "ago_gt":
    case "ago_ge":
    case "ahead_lt":
    case "ahead_le":
    case "ahead_gt":
    case "ahead_ge": {
      const { anchor, op }: TimeOperator = TIME_OPERATORS[id]

      return {
        kind: "time",
        field,
        anchor,
        op,
        duration: rule.kind === "time" ? rule.duration : null,
      }
    }

    case "not_empty":
      return { kind: "size", field, fn: rule.kind === "size" ? rule.fn : "size", op: ">", n: 0 }
    case "empty":
      return { kind: "size", field, fn: rule.kind === "size" ? rule.fn : "size", op: "==", n: 0 }
    // The compare ids returned above; they share the size branch only to keep the switch whole.
    case "eq":
    case "ne":
    case "gt":
    case "ge":
    case "lt":
    case "le":
    case "size_eq":
    case "size_ne":
    case "size_gt":
    case "size_ge":
    case "size_lt":
    case "size_le": {
      const op = sizeOpOf(id) ?? "=="
      const n = rule.kind === "size" && !(rule.n === 0) ? rule.n : null

      return { kind: "size", field, fn: rule.kind === "size" ? rule.fn : "size", op, n }
    }

    default:
      return unreachable(id)
  }
}

/** The item type of a list type (`list<acme.Order>` → `acme.Order`), or null. */
export function elementType(type: string | null | undefined): string | null {
  const m = /^list\s*[<[]\s*(.+?)\s*[>\]]$/.exec((type ?? "").trim())

  return m ? defined(m[1], "m[1]") : null
}

function pathsIn(condition: Condition | null, out: string[] = []): string[] {
  if (!condition) return out

  if (condition.kind === "group") {
    for (const item of condition.items) pathsIn(item, out)

    return out
  }

  out.push(condition.field)

  if (condition.kind === "compare" && condition.right?.kind === "path")
    out.push(condition.right.path)

  if (condition.kind === "items") pathsIn(condition.where, out)

  return out
}

interface ItemFieldsInput {
  fields: readonly ScopeEntry[]
  listPath: string
  variable: string
  where: Condition | null
}

/**
 * What a row inside "has an item where" may read: the item itself (`item`), the item's fields
 * (`item.status`: through any field of the scope with the item's type, else as the catalog lists
 * them on the list itself, plus the ones the condition already reads), then everything the outer condition may read.
 */
export function itemFields({ fields, listPath, variable, where }: ItemFieldsInput): ScopeEntry[] {
  const element = elementType(fieldType(fields, listPath))
  const out: ScopeEntry[] = [{ path: variable, type: element, origin: "local", label: "Each item" }]

  if (element) {
    const holder = fields.find((f) => f.type === element)

    if (holder) {
      for (const f of fields)
        if (f.path.startsWith(`${holder.path}.`)) {
          // "Each item › Status": the field's own words, after the item's.
          const words =
            f.label && holder.label && f.label.startsWith(holder.label)
              ? f.label.slice(holder.label.length)
              : null

          const entry: ScopeEntry = {
            path: `${variable}${f.path.slice(holder.path.length)}`,
            type: f.type,
            origin: "local",
          }

          if (words) entry.label = `Each item${words}`

          if (f.valueLabels) entry.valueLabels = f.valueLabels

          out.push(entry)
        }
    } else {
      for (const f of fields.find((entry) => entry.path === listPath)?.itemFields ?? []) {
        const entry: ScopeEntry = {
          path: `${variable}.${f.name}`,
          type: f.type,
          origin: "local",
          label: `Each item › ${f.label}`,
        }

        if (f.valueLabels) entry.valueLabels = f.valueLabels

        out.push(entry)
      }
    }
  }

  for (const path of pathsIn(where))
    if (path.startsWith(`${variable}.`) && !out.some((o) => o.path === path))
      out.push({ path, type: null, origin: "local" })

  return [...out, ...fields]
}

export function emptyRule(): Rule {
  return { kind: "compare", field: "", op: "==", right: null }
}

interface WithFieldInput {
  rule: Rule
  path: string
  fields: readonly ScopeEntry[]
}

/**
 * `rule` on another field. A field of the same kind of type keeps the operator and value (if the
 * type still offers that operator); another kind starts over with that type's default operator.
 */
export function withField({ rule, path, fields }: WithFieldInput): Rule {
  const type = fieldType(fields, path)
  const sameKind = rule.field !== "" && typeKind(fieldType(fields, rule.field)) === typeKind(type)
  const current = operatorOf(rule)

  if (sameKind && operatorsFor({ type }).includes(current)) return { ...rule, field: path }

  return { ...withOperator(emptyRule(), defaultOperator(type)), field: path }
}

interface LiteralForInput {
  type: string | null | undefined
  text: string
  previous?: Literal
}

/** A typed value as a literal of the field's type: enum and text are quoted strings, numbers stay numbers. */
export function literalFor({ type, text, previous }: LiteralForInput): Literal {
  const kind = typeKind(type)

  switch (kind) {
    case "number":
      return { kind: "number", text: text.trim() }
    case "bool":
      return { kind: "bool", value: text === "true" }
    case "unknown":
      // No declared type: keep the kind the value already had (a parsed number stays a number).
      if (previous?.kind === "number") return { kind: "number", text: text.trim() }

      if (previous?.kind === "bool") return { kind: "bool", value: text === "true" }

      return { kind: "string", value: text }
    case "enum":
    case "string":
    case "time":
    case "list":
    case "object":
      return { kind: "string", value: text }
    default:
      return unreachable(kind)
  }
}

/** A literal as the value box shows it. */
export function literalText(literal: Literal): string {
  switch (literal.kind) {
    case "string":
      return literal.value
    case "number":
      return literal.text
    case "bool":
      return literal.value ? "true" : "false"
    default:
      return unreachable(literal)
  }
}
