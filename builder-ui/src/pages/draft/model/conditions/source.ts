/** Where a value a rule compares with comes from: a literal, another field, or a parameter. Pure. */
import type { Operand } from "@/entities/flow"

/** Where a value to compare with comes from. */
export const SOURCES = ["value", "field", "param"] as const

export type Source = (typeof SOURCES)[number]

/** Where `right` comes from, or null while it is not set. */
export function sourceOf(right: Operand | null): Source | null {
  if (!right) return null

  if (right.kind === "literal") return "value"

  return right.path.startsWith("params.") ? "param" : "field"
}
