/**
 * The condition builder's state from the stored text: which view opens, the rows it reads, and
 * whether the rows are complete enough to write. Pure: no React.
 */
import type { Condition, Group } from "@/entities/flow"
import { asRoot, emptyRoot, parseCondition, isComplete } from "@/entities/flow"

/** What the builder shows: the rows, a custom rule read-only, or the expression editor. */
export type View = "builder" | "custom" | "expression"

/** The view and rows a stored text opens in (`optional`: empty starts with no rows). */
export function initial(value: string, optional: boolean): { view: View; root: Group } {
  if (value.trim() === "") return { view: "builder", root: optional ? emptyRoot() : asRoot(null) }

  const parsed = parseCondition(value)

  return parsed.ok
    ? { view: "builder", root: asRoot(parsed.condition) }
    : { view: "custom", root: emptyRoot() }
}

/** Whether "Use the builder" can show `text` (it parses, or it is empty). */
export function builderCanShow(text: string): boolean {
  return text.trim() === "" || parseCondition(text).ok
}

/** Whether every rule in `condition` is complete (only then is it written). */
export function rulesComplete(condition: Condition): boolean {
  return condition.kind === "group" ? condition.items.every(rulesComplete) : isComplete(condition)
}
