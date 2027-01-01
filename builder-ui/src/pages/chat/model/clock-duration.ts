import { isOneOf } from "@/shared/lib/guards"

/** Durations for a test chat's clock control (`15m`, `1h30m`, at most 30 days, as the API accepts). */
export const CLOCK_PRESETS = ["5m", "1h", "1d"] as const

/** The clock jumps a test chat offers (no duration grammar to learn). */
export const CLOCK_JUMPS: readonly { advance: string; label: string }[] = [
  { advance: "5m", label: "5 minutes" },
  { advance: "1h", label: "1 hour" },
  { advance: "1d", label: "1 day" },
]
const UNITS = ["d", "h", "m", "s"] as const

/** A duration's unit letter: days, hours, minutes, seconds. */
type DurationUnit = (typeof UNITS)[number]

const UNIT_SECONDS = { d: 86_400, h: 3_600, m: 60, s: 1 } satisfies Record<DurationUnit, number>

/** The longest clock jump the API takes, in seconds (30 days). */
export const MAX_ADVANCE_S = 30 * 86_400

/** Seconds in one of a unit (the pattern above only lets the four units through). */
function unitSeconds(unit: string | undefined): number {
  return isOneOf(UNITS, unit) ? UNIT_SECONDS[unit] : 1
}

/** Seconds in a duration such as `15m` or `1h30m`, or why it cannot be sent. */
export function parseDuration(
  raw: string,
): { ok: true; text: string; seconds: number } | { ok: false; reason: string } {
  const text = raw.trim().toLowerCase()

  if (!/^(\d+[dhms])+$/.test(text))
    return { ok: false, reason: "Write a duration such as 15m, 2h, 1d or 1h30m." }

  let seconds = 0

  for (const [, n, unit] of text.matchAll(/(\d+)([dhms])/g))
    seconds += Number(n) * unitSeconds(unit)

  if (seconds <= 0) return { ok: false, reason: "The duration must be more than zero." }

  if (seconds > MAX_ADVANCE_S) return { ok: false, reason: "At most 30 days at a time." }

  return { ok: true, text, seconds }
}
