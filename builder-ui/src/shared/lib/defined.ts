/**
 * `value` itself, or an error naming what was missing when it is null or undefined: the checked
 * stand-in for a non-null `!`.
 */
export function defined<T>(value: T, what: string): NonNullable<T> {
  if (value === undefined || value === null) throw new Error(`Missing ${what}`)

  return value
}
