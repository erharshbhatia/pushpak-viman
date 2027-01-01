/**
 * The typed model of a condition the builder can show: rules over one field each,
 * combined in AND/OR groups. It covers
 * a subset of CEL (graph-format §5): comparisons of a field with a literal, a parameter or
 * another field; `in [..]` and `in <list field>`; `has(x)`; `size(x)` / `count(x)` against a
 * whole number; a bare yes/no field; `!`; `list.exists(i, …)` / `!list.exists(i, …)` /
 * `list.all(i, …)` over the items of a list; `text.matches('re')`; the engine's
 * `within(a, b, pct)`; and time offsets (`now < t + duration('15m')`, `t < now + …`).
 * Anything else is a custom expression and stays text. Pure: no React.
 */

/** A CEL comparison operator. */
export type CompareOp = "==" | "!=" | ">" | ">=" | "<" | "<="
/** Every comparison operator, in the order the builder lists them. */
export const COMPARE_OPS: readonly CompareOp[] = ["==", "!=", ">", ">=", "<", "<="]

/** A literal as CEL writes it. Numbers keep their text (`2`, `2.50`, `-1`) so printing is exact. */
export type Literal =
  | { kind: "string"; value: string }
  | { kind: "number"; text: string }
  | { kind: "bool"; value: boolean }

/** The right side of a comparison: a literal, or a path (`params.x` is "a parameter", else "another field"). */
export type Operand = { kind: "literal"; literal: Literal } | { kind: "path"; path: string }

/** `field op right`; `right` is null while the row is unfinished. */
export interface CompareRule {
  kind: "compare"
  field: string
  op: CompareOp
  right: Operand | null
}

/** `field in [..]` ("is one of"), or `!(field in [..])` ("is not one of"). */
export interface InRule {
  kind: "in"
  field: string
  negated: boolean
  values: Literal[]
}

/** `has(field)` ("exists"), or `!has(field)`. */
export interface ExistsRule {
  kind: "exists"
  field: string
  negated: boolean
}

/** A yes/no field read as is (`field`, "is yes") or negated (`!field`, "is no"). */
export interface TruthyRule {
  kind: "truthy"
  field: string
  negated: boolean
}

/** `size(field) op n` or `count(field) op n` ("has N items", "is not empty"); `n` null while unfinished. */
export interface SizeRule {
  kind: "size"
  field: string
  fn: "size" | "count"
  op: CompareOp
  n: number | null
}

/** `field in list` ("is in the list"), or `!(field in list)`; `list` is a list field, '' while unfinished. */
export interface MemberRule {
  kind: "member"
  field: string
  negated: boolean
  list: string
}

/**
 * Over the items of the list `field`: `field.exists(v, where)` ("has an item where"),
 * `!field.exists(v, where)` ("has no item where"), `field.all(v, where)` ("has only items
 * where"). Inside `where`, `v` is the item (`v.status`); `where` is null while unfinished.
 */
export interface ItemsRule {
  kind: "items"
  field: string
  quantifier: "any" | "none" | "all"
  variable: string
  where: Condition | null
}

/** `field.matches('re')` ("matches the pattern"), or `!field.matches(..)`; `pattern` null while unfinished. */
export interface MatchesRule {
  kind: "matches"
  field: string
  negated: boolean
  pattern: string | null
}

/**
 * The engine's `within(a, b, pct)` (graph-format §5.3): true when the number `field` is within
 * `pct` percent of `other` (inclusive); `!within(..)` is "is not within". Null parts are unfinished.
 */
export interface WithinRule {
  kind: "within"
  field: string
  negated: boolean
  other: Operand | null
  pct: Operand | null
}

/** A duration in a time offset: `duration('15m')`, `duration(params.x)`, or `duration(string(params.x) + 'm')`. */
export type DurationSpec =
  | { kind: "fixed"; text: string }
  | { kind: "param"; name: string }
  | { kind: "param_unit"; name: string; unit: "s" | "m" | "h" | "d" }

/** The comparisons a time offset can use (no equality). */
export type TimeOp = "<" | "<=" | ">" | ">="

/**
 * A time field against now, offset by a duration. `ago`: `now op field + d` (`now < t + 15m`
 * is "t is less than 15 minutes ago"); `ahead`: `field op now + d` (`t < now + 2h` is "t is
 * less than 2 hours from now"). `duration` null while unfinished.
 */
export interface TimeRule {
  kind: "time"
  field: string
  anchor: "ago" | "ahead"
  op: TimeOp
  duration: DurationSpec | null
}

/** One row of the builder: a rule over one field. */
export type Rule =
  | CompareRule
  | InRule
  | ExistsRule
  | TruthyRule
  | SizeRule
  | MemberRule
  | ItemsRule
  | MatchesRule
  | WithinRule
  | TimeRule

/** Rules and groups joined by `&&` (and) or `||` (or); `negated` prints `!( … )`. */
export interface Group {
  kind: "group"
  join: "and" | "or"
  negated: boolean
  items: Condition[]
}

export type Condition = Rule | Group

/** What `parseCondition` returns: the model, or why the text is a custom expression. */
export type Parsed = { ok: true; condition: Condition } | { ok: false; reason: string }
