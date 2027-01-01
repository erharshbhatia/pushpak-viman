/** Plain-words times for open previews: how long until one expires, how long since it opened. */
/** `in 12 min`, `in 40 s`, `expired`: the time left until `iso` from `now`. */
export function timeLeft(iso: string, now: number): string {
  const ms = new Date(iso).getTime() - now

  if (Number.isNaN(ms)) return iso

  if (ms <= 0) return "expired"

  const s = Math.round(ms / 1000)

  if (s < 90) return `in ${s} s`

  const m = Math.round(s / 60)

  return m < 90 ? `in ${m} min` : `in ${Math.round(m / 60)} h`
}

/** `just now`, `3 min ago`, `2 h ago`: the time since `iso` at `now`. */
export function timeSince(iso: string, now: number): string {
  const ms = now - new Date(iso).getTime()

  if (Number.isNaN(ms)) return iso

  const m = Math.round(ms / 60_000)

  if (m < 1) return "just now"

  return m < 90 ? `${m} min ago` : `${Math.round(m / 60)} h ago`
}
