/**
 * The split's "how many items" preset: one pick of a list makes the
 * routes a count split needs at once: "has exactly 1 item", and the otherwise route for none
 * or several (no half-built extra condition for the author to delete). The route
 * is a plain condition the builder reads back in words. Pure; engine-generic.
 */
import { typeKind } from "@/entities/flow"
import type { ScopeEntry } from "@/entities/flow"

/** The conditions of an "exactly 1 / otherwise" split on the list at `path`. */
export function countRangeConditions(path: string): string[] {
  return [`size(${path}) == 1`]
}

/** The lists a count split may read here: saved before the step (or not known), never "never". */
export function countableFields(scope: readonly ScopeEntry[]): ScopeEntry[] {
  return scope.filter(
    (f) => typeKind(f.type) === "list" && f.origin !== "local" && f.availability !== "never",
  )
}
