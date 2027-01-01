import { defined } from "@/shared/lib/defined"
/**
 * Durations as a number and a unit: `15m` reads as 15 minutes, `1h30m` as 90
 * minutes, a bare integer as seconds, `params.x` as a parameter; anything else is a formula.
 * Writing a number and unit gives the engine's duration literal (`90m`); a plain-language echo
 * ("1 hour 30 minutes") says what the value means. Pure.
 */
import { isOneOf, lookup } from "@/shared/lib/guards"
import type { JsonValue } from "@/shared/lib/json"

import { PARAM_PATH } from "./cel-literal"
import { cleared, DURATION_LITERAL } from "./field-values"

/** The units a duration is typed in. */
export const DURATION_UNITS = ["s", "m", "h", "d"] as const
export type DurationUnit = (typeof DURATION_UNITS)[number]

export const UNIT_LABELS = {
  s: "seconds",
  m: "minutes",
  h: "hours",
  d: "days",
} satisfies Record<DurationUnit, string>

const SECONDS = {
  ns: 1e-9,
  us: 1e-6,
  ms: 1e-3,
  s: 1,
  m: 60,
  h: 3600,
  d: 86400,
} satisfies Record<string, number>

/** A stored duration as the editor shows it: empty, an amount, a parameter or a formula. */
type DurationState =
  | { mode: "empty" }
  | { mode: "amount"; amount: string; unit: DurationUnit; seconds: number }
  | { mode: "param"; name: string }
  | { mode: "formula"; source: string }

/** Total seconds of a duration literal, or null. */
export function literalSeconds(text: string): number | null {
  if (!DURATION_LITERAL.test(text)) return null

  let total = 0

  for (const match of text.matchAll(/(\d+(?:\.\d+)?)(ns|us|ms|s|m|h|d)/g)) {
    total +=
      Number(match[1]) *
      defined(lookup(SECONDS, defined(match[2], "match[2]")), "lookup(SECONDS, match[2])")
  }

  return total
}

/** The largest unit that shows `seconds` as a whole number (seconds as a last resort). */
export function bestUnit(seconds: number): { amount: string; unit: DurationUnit } {
  for (const unit of ["d", "h", "m"] as const) {
    const size = SECONDS[unit]

    if (seconds >= size && Number.isInteger(seconds / size))
      return { amount: String(seconds / size), unit }
  }

  return { amount: trimNumber(seconds), unit: "s" }
}

function trimNumber(n: number): string {
  return String(Number(n.toFixed(3)))
}

/** A stored duration value as the editor shows it. */
export function readDuration(value: JsonValue | undefined): DurationState {
  if (value === undefined || value === null || value === "") return { mode: "empty" }

  if (typeof value === "number")
    return { mode: "amount", amount: String(value), unit: "s", seconds: value }

  if (typeof value !== "string") return { mode: "formula", source: JSON.stringify(value) }

  const seconds = literalSeconds(value)

  if (seconds !== null) {
    const single = /^(\d+(?:\.\d+)?)(s|m|h|d)$/.exec(value)
    const unit = single?.[2]

    if (single && isOneOf(DURATION_UNITS, unit))
      return { mode: "amount", amount: defined(single[1], "single[1]"), unit, seconds }

    return { mode: "amount", ...bestUnit(seconds), seconds }
  }

  const param = PARAM_PATH.exec(value)

  if (param) return { mode: "param", name: defined(param[1], "param[1]") }

  return { mode: "formula", source: value }
}

interface WriteAmountInput {
  amount: string
  unit: DurationUnit
  previous: JsonValue | undefined
}

/**
 * The stored value for `amount` `unit`. An amount that is not a non-negative number keeps the
 * previous value (the input shows the problem). Whole seconds stored as an integer stay one.
 */
export function writeAmount({ amount, unit, previous }: WriteAmountInput): JsonValue | undefined {
  const trimmed = amount.trim()

  if (trimmed === "") return cleared(previous)

  if (!/^\d+(\.\d+)?$/.test(trimmed)) return previous

  if (unit === "s" && typeof previous === "number" && /^\d+$/.test(trimmed)) return Number(trimmed)

  return `${Number(trimmed)}${unit}`
}

/** "1 hour 30 minutes", "15 minutes", "2.5 seconds". */
export function describeSeconds(seconds: number): string {
  if (seconds === 0) return "0 seconds"

  const parts: string[] = []
  let rest = seconds

  for (const [unit, size] of [
    ["day", 86400],
    ["hour", 3600],
    ["minute", 60],
  ] as const) {
    const n = Math.floor(rest / size)

    if (n > 0) {
      parts.push(`${n} ${unit}${n === 1 ? "" : "s"}`)
      rest -= n * size
    }
  }

  if (rest > 0) {
    const s = trimNumber(rest)

    parts.push(`${s} second${s === "1" ? "" : "s"}`)
  }

  return parts.join(" ")
}

/** The verb an echo uses for a duration field (by its key). */
export function durationVerb(key: string): string {
  switch (key) {
    case "duration":
      return "waits"
    case "timeout":
      return "times out after"
    case "sla":
      return "a person should pick it up within"
    case "prompt_ttl":
      return "the question expires after"
    case "deadline":
      return "all calls must finish within"
    default:
      return "lasts"
  }
}
