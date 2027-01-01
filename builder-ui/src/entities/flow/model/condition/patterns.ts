/**
 * Common text patterns: the regular expressions "matches the pattern" offers by name,
 * so authors pick "10-digit mobile number" instead of writing `^[0-9]{10}$`. CEL's `matches()`
 * finds the pattern anywhere in the text (RE2), so every preset is anchored with `^…$` to
 * match the whole value. COLLECT presets reuse them for `validate`. Pure.
 */

/** A named pattern the builder offers for "matches the pattern". */
export interface PatternPreset {
  id: string
  label: string
  /** RE2 syntax, anchored; no backslashes, so it reads the same in YAML and CEL. */
  pattern: string
}

/** The patterns the builder offers by name. */
export const PATTERN_PRESETS: readonly PatternPreset[] = [
  { id: "mobile", label: "10-digit mobile number", pattern: "^[0-9]{10}$" },
  { id: "email", label: "email address", pattern: "^[^@ ]+@[^@ ]+[.][^@ ]+$" },
  { id: "digits", label: "digits only", pattern: "^[0-9]+$" },
  { id: "postcode", label: "PIN / postcode (6 digits)", pattern: "^[0-9]{6}$" },
  { id: "alnum", label: "letters and digits only (an id)", pattern: "^[A-Za-z0-9]+$" },
  { id: "year_month", label: "year and month (YYYY-MM)", pattern: "^[0-9]{4}-[0-9]{2}$" },
  { id: "date", label: "date (YYYY-MM-DD)", pattern: "^[0-9]{4}-[0-9]{2}-[0-9]{2}$" },
]

/** The preset whose pattern is exactly `pattern`, if any. */
export function patternPreset(pattern: string | null): PatternPreset | null {
  return PATTERN_PRESETS.find((p) => p.pattern === pattern) ?? null
}
