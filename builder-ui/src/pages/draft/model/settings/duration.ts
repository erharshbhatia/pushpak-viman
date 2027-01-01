import { lookup } from "@/shared/lib/guards"
/**
 * A duration as a number and a unit: "wait [24] [hours]" writes `24h`,
 * so nobody types the duration syntax or reads its regex. Reads any duration the graph format
 * accepts (`1h30m`, `90s`) and shows it in the largest unit that divides it. Pure.
 */

/** The units the duration picker offers, smallest first. */
export const DURATION_UNITS = ["minutes", "hours", "days"] as const
export type DurationUnit = (typeof DURATION_UNITS)[number]

const SECONDS: Record<DurationUnit, number> = { minutes: 60, hours: 3600, days: 86400 }
const SUFFIX: Record<DurationUnit, string> = { minutes: "m", hours: "h", days: "d" }
const UNIT_OF = { m: "minutes", h: "hours", d: "days" } satisfies Record<string, DurationUnit>
const PART_SECONDS = {
  ns: 1e-9,
  us: 1e-6,
  ms: 1e-3,
  s: 1,
  m: 60,
  h: 3600,
  d: 86400,
} satisfies Record<string, number>
const WHOLE = /^(?:\d+(?:\.\d+)?(?:ns|us|ms|s|m|h|d))+$/
const PART = /(\d+(?:\.\d+)?)(ns|us|ms|s|m|h|d)/g
const SINGLE = /^(\d+)(m|h|d)$/

/** `24h` → `{amount: 24, unit: 'hours'}`; `1h30m` → 90 minutes; null when it is not a duration. */
export function splitDuration(text: string): { amount: number; unit: DurationUnit } | null {
  const trimmed = text.trim()

  if (!WHOLE.test(trimmed)) return null

  // One whole number in minutes, hours or days reads as written (`24h` stays 24 hours).
  const single = SINGLE.exec(trimmed)

  if (single)
    return { amount: Number(single[1]), unit: lookup(UNIT_OF, single[2] ?? "h") ?? "hours" }

  let seconds = 0

  for (const [, amount, unit] of trimmed.matchAll(PART))
    seconds += Number(amount) * (lookup(PART_SECONDS, unit ?? "s") ?? 0)

  for (const unit of ["days", "hours"] as const) {
    if (seconds >= SECONDS[unit] && seconds % SECONDS[unit] === 0)
      return { amount: seconds / SECONDS[unit], unit }
  }

  return { amount: Math.max(1, Math.ceil(seconds / 60)), unit: "minutes" }
}

/** `{24, 'hours'}` → `24h`. */
export function joinDuration(amount: number, unit: DurationUnit): string {
  return `${Math.max(1, Math.round(amount))}${SUFFIX[unit]}`
}
