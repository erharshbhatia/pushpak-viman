import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
/**
 * Small wording helpers for the story cards: codes and tool names in plain words,
 * durations in words, and text cut and wrapped to a card. Pure; engine-generic.
 */

/** `TECHNICIAN_ALLOCATED` → "Technician allocated", `not_found` → "Not found". */
export function humanise(code: string): string {
  const words = code
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_.\-\s]+/g, " ")
    .trim()
    .toLowerCase()

  return words ? words.charAt(0).toUpperCase() + words.slice(1) : ""
}

/**
 * A tool's operation in words: `crm.get_order_status` → "Get order status"; a
 * one-word operation takes what it acts on from the name before it: `engine.counter.get` →
 * "Get counter".
 */
export function humaniseTool(name: string): string {
  const parts = name.split(".")
  const op = parts.at(-1) ?? name
  const subject = parts.length > 2 ? parts.at(-2) : undefined

  if (subject && !/[_\s]/.test(op)) return humanise(`${op} ${subject}`)

  return humanise(op)
}

/** A `ctx` path in words, without the root: `ctx.order.order_no` → "order order no". */
export function pathWords(path: string): string {
  const parts = path.trim().split(".")
  const rest = parts[0] === "ctx" || parts[0] === "params" ? parts.slice(1) : parts

  return rest.map((p) => p.replace(/_/g, " ")).join(" ")
}

const UNITS = {
  s: ["second", "seconds"],
  m: ["minute", "minutes"],
  h: ["hour", "hours"],
  d: ["day", "days"],
  w: ["week", "weeks"],
} satisfies Record<string, [string, string]>

const UNIT_SECONDS = {
  s: 1,
  m: 60,
  h: 3600,
  d: 86400,
  w: 604800,
} satisfies Record<string, number>

/**
 * A duration literal (`72h`, `15m`, `1h30m`, `2d`) in words ("3 days", "1 hour 30 minutes").
 * Whole days read better than hours, so `72h` is "3 days". Not a duration: null.
 */
export function durationText(text: string): string | null {
  const trimmed = text.trim().replace(/^['"]|['"]$/g, "")

  if (!/^(\d+\s*[smhdw]\s*)+$/.test(trimmed)) return null

  let seconds = 0

  for (const [, n, unit] of trimmed.matchAll(/(\d+)\s*([smhdw])/g)) {
    const factor = unit === undefined ? 0 : (lookup(UNIT_SECONDS, unit) ?? 0)

    seconds += Number(n) * factor
  }

  if (seconds === 0) return null

  const parts: string[] = []
  let left = seconds

  for (const [unit, size] of [
    ["d", 86400],
    ["h", 3600],
    ["m", 60],
    ["s", 1],
  ] as const) {
    const n = Math.floor(left / size)

    if (n > 0) {
      const [one, many] = UNITS[unit]

      parts.push(`${n} ${n === 1 ? one : many}`)
      left -= n * size
    }
  }

  return parts.join(" ")
}

/** The first `max` characters of `text` on one line, cut at a word with "…". */
export function firstChars(text: string, max: number): string {
  const flat = text.replace(/\s+/g, " ").trim()

  if (flat.length <= max) return flat

  const cut = flat.slice(0, max)
  const space = cut.lastIndexOf(" ")

  return `${(space > max * 0.6 ? cut.slice(0, space) : cut).trimEnd()}…`
}

interface WrapInput {
  text: string
  perLine: number
  maxLines: number
}

/**
 * `text` word-wrapped to lines of at most `perLine` characters, at most `maxLines` lines (the
 * last one ending in "…" when text was left over). Cards draw exactly these lines, so the
 * layout and the drawing agree on the card's height.
 */
export function wrap({ text, perLine, maxLines }: WrapInput): string[] {
  const words = text.replace(/\s+/g, " ").trim().split(" ").filter(Boolean)
  const all: string[] = []
  let line = ""

  for (const word of words) {
    const piece = word.length > perLine ? `${word.slice(0, perLine - 1)}…` : word

    if (line === "") line = piece
    else if (line.length + 1 + piece.length <= perLine) line = `${line} ${piece}`
    else {
      all.push(line)
      line = piece
    }
  }

  if (line) all.push(line)

  if (all.length <= maxLines) return all

  const lines = all.slice(0, maxLines)
  const last = defined(lines[maxLines - 1], "lines[maxLines - 1]")

  if (!last.endsWith("…"))
    lines[maxLines - 1] = `${last.length >= perLine ? last.slice(0, perLine - 1) : last}…`

  return lines
}
