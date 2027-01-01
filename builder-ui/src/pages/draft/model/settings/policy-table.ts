/**
 * A policy (graph-format §7: `output`, ordered `rules[] {id, when, then}`, `on_unknown`) as a
 * decision table: one row per rule, one column per output field (plus any `then` key a rule sets
 * without declaring it). Each `then` cell is typed by its output (text, enum, bool, number, or a
 * formula) and stored as the engine reads it; a rule with `when: true`
 * at the end is the pinned "Otherwise" row. Unknown keys of the policy and of each rule are
 * kept. Pure: no React.
 */

import { NUMBER_LITERAL, parseStringLiteral, quoteString } from "@/entities/flow"
import { enumValues } from "@/pages/draft/model/values/value-mode"
import { defined } from "@/shared/lib/defined"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

/** One rule of the policy as a table row. */
export interface PolicyRow {
  id: string
  when: JsonValue
  then: JsonObject
  /** The rule's keys besides id/when/then, kept as they were. */
  rest: JsonObject
}

/** A policy read as a decision table: its columns, its rule rows and its `on_unknown`. */
export interface PolicyTable {
  columns: string[]
  /** Columns that are not declared output fields: `then` keys a rule or `on_unknown` sets anyway. */
  undeclared: string[]
  rows: PolicyRow[]
  onUnknown: JsonObject | null
}

/** Read `policy` as a decision table (undeclared `then` keys become extra columns). */
export function policyTable(policy: JsonObject): PolicyTable {
  const output = asObject(policy.output)
  const rules = Array.isArray(policy.rules) ? policy.rules : []
  const rows = rules.map((raw): PolicyRow => {
    const { id, when, then, ...rest } = asObject(raw)

    return { id: typeof id === "string" ? id : "", when: when ?? "", then: asObject(then), rest }
  })
  const onUnknown =
    policy.on_unknown === null || policy.on_unknown === undefined
      ? null
      : asObject(policy.on_unknown)
  const columns = Object.keys(output)
  const undeclared: string[] = []

  for (const then of [...rows.map((r) => r.then), onUnknown ?? {}]) {
    for (const key of Object.keys(then)) {
      if (columns.includes(key)) continue

      columns.push(key)
      undeclared.push(key)
    }
  }

  return { columns, undeclared, rows, onUnknown }
}

/** A change to a policy's output fields that its rules must follow. */
export type OutputChange =
  | { kind: "rename"; from: string; to: string }
  | { kind: "remove"; name: string }

interface WithOutputInput {
  policy: JsonObject
  output: JsonObject
  change?: OutputChange
}

/**
 * The policy with `output` replaced, and every rule's `then` and `on_unknown` following `change`:
 * a renamed field's key is renamed, a removed field's key is removed. Without this a rule keeps
 * setting the old key, an undeclared output nobody sees.
 */
export function withOutput({ policy, output, change }: WithOutputInput): JsonObject {
  if (!change) return { ...policy, output }

  const follow = (then: JsonObject): JsonObject => {
    if (change.kind === "remove")
      return Object.fromEntries(Object.entries(then).filter(([k]) => k !== change.name))

    if (!(change.from in then) || change.to in then) return then

    return Object.fromEntries(
      Object.entries(then).map(([k, v]) => [k === change.from ? change.to : k, v]),
    )
  }
  const table = policyTable(policy)
  const next = withTable(policy, {
    ...table,
    rows: table.rows.map((row) => ({ ...row, then: follow(row.then) })),
    onUnknown: table.onUnknown === null ? null : follow(table.onUnknown),
  })

  return { ...next, output }
}

/** The table without `column` in any rule or in `on_unknown` (removing an undeclared key). */
export function withoutColumn(table: PolicyTable, column: string): PolicyTable {
  const drop = (then: JsonObject) =>
    Object.fromEntries(Object.entries(then).filter(([k]) => k !== column))

  return {
    ...table,
    columns: table.columns.filter((c) => c !== column),
    undeclared: table.undeclared.filter((c) => c !== column),
    rows: table.rows.map((row) => ({ ...row, then: drop(row.then) })),
    onUnknown: table.onUnknown === null ? null : drop(table.onUnknown),
  }
}

/** Write a table back into `policy`, keeping its other keys. */
export function withTable(policy: JsonObject, table: PolicyTable): JsonObject {
  return {
    ...policy,
    rules: table.rows.map((row) => ({ ...row.rest, id: row.id, when: row.when, then: row.then })),
    on_unknown: table.onUnknown,
  }
}

/** The text a CEL source cell shows. */
export function celText(value: JsonValue | undefined): string {
  if (value === undefined || value === null) return ""

  return typeof value === "string" ? value : JSON.stringify(value)
}

/** A CEL source from edited text: `true`/`false`/numbers become YAML literals, the rest text. */
export function celFromText(text: string): JsonValue {
  const trimmed = text.trim()

  if (trimmed === "true") return true

  if (trimmed === "false") return false

  if (/^-?\d+(\.\d+)?$/.test(trimmed)) return Number(trimmed)

  return text
}

interface SetCellInput {
  row: PolicyRow
  column: string
  text: string
}

/** Set one `then` cell; an empty cell removes the key (the rule leaves that output unset). */
export function setCell({ row, column, text }: SetCellInput): PolicyRow {
  const then = { ...row.then }

  if (text.trim() === "") delete then[column]
  else then[column] = celFromText(text)

  return { ...row, then }
}

interface MoveRowInput {
  rows: PolicyRow[]
  index: number
  delta: -1 | 1
}

/** The rows with row `index` moved one place up (`-1`) or down (`1`); unchanged at an end. */
export function moveRow({ rows, index, delta }: MoveRowInput): PolicyRow[] {
  const target = index + delta

  if (target < 0 || target >= rows.length) return rows

  const next = [...rows]

  ;[next[index], next[target]] = [
    defined(next[target], "next[target]"),
    defined(next[index], "next[index]"),
  ]

  return next
}

/** A new catch-all rule with the next free `R<n>` id. */
export function newRow(rows: PolicyRow[]): PolicyRow {
  const ids = new Set(rows.map((r) => r.id))
  let n = rows.length + 1

  while (ids.has(`R${n}`)) n++

  return { id: `R${n}`, when: "true", then: {}, rest: {} }
}

/** A rule whose `when` is `true` matches everything: the table shows it as "Otherwise". */
export function isOtherwise(row: PolicyRow): boolean {
  return row.when === true || (typeof row.when === "string" && row.when.trim() === "true")
}

/** Whether the last rule is the catch-all, pinned at the bottom of the table. */
export function hasOtherwise(rows: readonly PolicyRow[]): boolean {
  const last = rows[rows.length - 1]

  return last !== undefined && isOtherwise(last)
}

/** A new rule goes above a pinned "Otherwise" row (it would never match below it). */
export function addRule(rows: PolicyRow[]): PolicyRow[] {
  const row: PolicyRow = { ...newRow(rows), when: "" }

  return hasOtherwise(rows)
    ? [...rows.slice(0, -1), row, defined(rows[rows.length - 1], "rows[rows.length - 1]")]
    : [...rows, row]
}

/** The rows with a pinned "Otherwise" rule added at the end, under a free id. */
export function addOtherwise(rows: PolicyRow[]): PolicyRow[] {
  const ids = new Set(rows.map((r) => r.id))
  let id = "OTHERWISE"

  for (let n = 2; ids.has(id); n++) id = `OTHERWISE_${n}`

  return [...rows, { id, when: true, then: {}, rest: {} }]
}

/**
 * How a `then` cell is edited, from its output's declared type:
 * text for `string`, a dropdown for `enum[…]`, a checkbox for `bool`, a number for `int` and
 * `decimal`; any other type (or an undeclared column) is a formula.
 */
export type CellKind =
  | { kind: "text" }
  | { kind: "enum"; options: string[] }
  | { kind: "bool" }
  | { kind: "number" }
  | { kind: "formula" }

/** How a `then` cell of an output declared as `type` is edited. */
export function cellKindOf(type: string | null | undefined): CellKind {
  const t = (type ?? "").trim()
  const options = enumValues(t)

  if (options) return { kind: "enum", options }

  if (t === "string") return { kind: "text" }

  if (t === "bool") return { kind: "bool" }

  if (t === "int" || t === "decimal") return { kind: "number" }

  return { kind: "formula" }
}

/** The declared type of each output column (`null` for a column no output declares). */
export function columnTypes(
  policy: JsonObject,
  columns: readonly string[],
): Record<string, string | null> {
  const output = asObject(policy.output)

  return Object.fromEntries(
    columns.map((c) => {
      const type = asObject(output[c]).type

      return [c, typeof type === "string" ? type : null]
    }),
  )
}

/** A cell as its kind shows it: a literal (`text` is its plain value) or a formula (`text` is CEL). */
export interface CellState {
  literal: boolean
  text: string
}

/** How a stored `then` value shows in a cell of `kind`. */
export function readCell(value: JsonValue | undefined, kind: CellKind): CellState {
  if (value === undefined || value === null) return { literal: kind.kind !== "formula", text: "" }

  switch (kind.kind) {
    case "text":
    case "enum": {
      if (typeof value !== "string") return { literal: false, text: celText(value) }

      const text = parseStringLiteral(value)

      return text !== null && quoteString(text) === value
        ? { literal: true, text }
        : { literal: false, text: value }
    }

    case "bool":
      if (typeof value === "boolean") return { literal: true, text: String(value) }

      return value === "true" || value === "false"
        ? { literal: true, text: value }
        : { literal: false, text: celText(value) }
    case "number":
      if (typeof value === "number") return { literal: true, text: String(value) }

      return typeof value === "string" && NUMBER_LITERAL.test(value)
        ? { literal: true, text: value }
        : { literal: false, text: celText(value) }
    case "formula":
      // The stored source as written.
      return { literal: false, text: celText(value) }
    default:
      return unreachable(kind)
  }
}

interface WriteCellInput {
  kind: CellKind
  state: CellState
  previous: JsonValue | undefined
}

/**
 * The stored value for a cell. A literal is written in the engine's form (a quoted string, a
 * YAML bool or number); a bool or number stored as text stays text. Empty clears the cell.
 */
export function writeCell({ kind, state, previous }: WriteCellInput): JsonValue | undefined {
  if (!state.literal || kind.kind === "formula") {
    return state.text.trim() === "" ? undefined : celFromText(state.text)
  }

  switch (kind.kind) {
    case "text":
      return quoteString(state.text)
    case "enum":
      return state.text === "" ? undefined : quoteString(state.text)
    case "bool": {
      const on = state.text === "true"

      return typeof previous === "string" ? String(on) : on
    }

    case "number": {
      const trimmed = state.text.trim()

      if (trimmed === "") return undefined

      if (!NUMBER_LITERAL.test(trimmed)) return trimmed

      return typeof previous === "string" ? trimmed : Number(trimmed)
    }

    default:
      return unreachable(kind)
  }
}

interface SetThenInput {
  then: JsonObject
  column: string
  value: JsonValue | undefined
}

/** Set one `then` value (`undefined` removes the key: the rule leaves that output unset). */
export function setThen({ then, column, value }: SetThenInput): JsonObject {
  const next = { ...then }

  if (value === undefined) delete next[column]
  else next[column] = value

  return next
}

/** An enum literal that is not one of the declared values (a typo such as `'BILLNG'`). */
export function enumMismatch(kind: CellKind, state: CellState): string | null {
  if (kind.kind !== "enum" || !state.literal || state.text === "") return null

  return kind.options.includes(state.text) ? null : state.text
}
