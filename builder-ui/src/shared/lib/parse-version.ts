/** A positive integer route or query value, or null. */
export function parseVersion(value: string | null | undefined): number | null {
  if (!value || !/^\d+$/.test(value)) return null

  const n = Number(value)

  return n >= 1 ? n : null
}
