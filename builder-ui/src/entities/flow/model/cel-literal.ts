import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
/**
 * CEL literals as the value widgets write and read them (graph-format §5): quoted, escaped
 * string literals, number and bool literals, field paths, list-of-strings literals. Pure: no
 * React, no API. Every reader is the exact inverse of its writer, so a stored value is only
 * shown as a literal when writing that literal back gives the same text (lossless round trip).
 */

/** Write `text` as a single-quoted CEL string literal (`'it\'s'`). */
export function quoteString(text: string): string {
  const body = text
    .replace(/\\/g, "\\\\")
    .replace(/'/g, "\\'")
    .replace(/\n/g, "\\n")
    .replace(/\r/g, "\\r")
    .replace(/\t/g, "\\t")

  return `'${body}'`
}

const ESCAPES = {
  "\\": "\\",
  "'": "'",
  '"': '"',
  n: "\n",
  r: "\r",
  t: "\t",
} satisfies Record<string, string>

/**
 * Read a whole-source CEL string literal (`'x'` or `"x"`, simple escapes only) into its text.
 * `null` for anything else: concatenations, raw or triple-quoted strings, other escapes.
 */
export function parseStringLiteral(source: string): string | null {
  const quote = source[0]

  if ((quote !== "'" && quote !== '"') || source.length < 2 || source.startsWith(quote.repeat(3)))
    return null

  let out = ""

  for (let i = 1; i < source.length; i++) {
    const ch = defined(source[i], "source[i]")

    if (ch === "\\") {
      const next = lookup(ESCAPES, source[i + 1] ?? "")

      if (next === undefined) return null

      out += next
      i++
    } else if (ch === quote) {
      return i === source.length - 1 ? out : null
    } else if (ch === "\n") {
      return null
    } else {
      out += ch
    }
  }

  return null
}

/** A plain decimal number literal (`3`, `-2`, `0.5`). */
export const NUMBER_LITERAL = /^-?\d+(\.\d+)?$/

/** Roots a stored value can read (graph-format §5.1), except `params` (its own mode). */
const FIELD_ROOTS = ["ctx", "input", "turn", "conversation", "traversal"] as const

/**
 * `ctx.account.account_id`, `input.topic`, `turn.text`: a dotted path from a data root; the only
 * indexing is `[0]` followed by a field, a list's first record's field (`ctx.accounts[0].account_id`).
 */
export const FIELD_PATH = new RegExp(
  `^(?:${FIELD_ROOTS.join("|")})\\.[A-Za-z_][A-Za-z0-9_]*(?:\\.[A-Za-z_][A-Za-z0-9_]*|\\[0\\]\\.[A-Za-z_][A-Za-z0-9_]*)*$`,
)

export const PARAM_PATH = /^params\.([A-Za-z_][A-Za-z0-9_]*)$/

/** A CEL list of string literals, written the way stored graphs write it (`['A', 'B']`). */
export function stringListLiteral(items: readonly string[]): string {
  return `[${items.map(quoteString).join(", ")}]`
}

/**
 * Read a CEL list of string literals (`['A', 'B']`, `["A"]`, `[]`). `null` when the source is
 * anything else (an expression, a list with non-literal items).
 */
export function parseStringList(source: string): string[] | null {
  const trimmed = source.trim()

  if (!trimmed.startsWith("[") || !trimmed.endsWith("]")) return null

  const inner = trimmed.slice(1, -1).trim()

  if (inner === "") return []

  const items: string[] = []
  let rest = inner

  while (rest.length > 0) {
    const end = literalEnd(rest)

    if (end < 0) return null

    const parsed = parseStringLiteral(rest.slice(0, end + 1))

    if (parsed === null) return null

    items.push(parsed)
    rest = rest.slice(end + 1).trim()

    if (rest === "") break

    if (!rest.startsWith(",")) return null

    rest = rest.slice(1).trim()
  }

  return items
}

/** Index of the closing quote of the string literal that starts `text`, or -1. */
function literalEnd(text: string): number {
  const quote = text[0]

  if (quote !== "'" && quote !== '"') return -1

  for (let i = 1; i < text.length; i++) {
    if (text[i] === "\\") i++
    else if (text[i] === quote) return i
  }

  return -1
}
