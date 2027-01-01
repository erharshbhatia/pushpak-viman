import { defined } from "@/shared/lib/defined"

/**
 * Edits the builder makes to a condition tree (pure; each returns a new tree). The builder
 * always edits a root group; a position is the list of item indexes from the root (`[1, 0]` is
 * the first item of the root's second item). "+ and" / "+ or" add a row where the reading
 * stays natural: within a group of the same join, else beside the group in its parent of that
 * join, else by wrapping the group (`a and b`, + or → `(a and b) or …`).
 */
import type { Condition, Group, Rule } from "./ast"
import { emptyRule } from "./fields"

/** Where an item sits: its index in the root, then in each nested group. */
export type Position = readonly number[]

/** The root group for a parsed condition (a single rule becomes a group of one). */
export function asRoot(condition: Condition | null): Group {
  if (!condition) return { kind: "group", join: "and", negated: false, items: [emptyRule()] }

  if (condition.kind === "group" && !condition.negated) return condition

  return { kind: "group", join: "and", negated: false, items: [condition] }
}

/** A root with no rows (an optional condition, e.g. a guard, before one is added). */
export function emptyRoot(): Group {
  return { kind: "group", join: "and", negated: false, items: [] }
}

/** The item at `position`, or null when the position does not exist. */
function itemAt(root: Group, position: Position): Condition | null {
  let current: Condition = root

  for (const index of position) {
    if (current.kind !== "group") return null

    const next: Condition | undefined = current.items[index]

    if (!next) return null

    current = next
  }

  return current
}

interface UpdateInput {
  root: Group
  position: Position
  fn: (c: Condition) => Condition | null
}

function update({ root, position, fn }: UpdateInput): Group {
  const go = (node: Condition, depth: number): Condition | null => {
    if (depth === position.length) return fn(node)

    if (node.kind !== "group") return node

    const at = defined(position[depth], "position[depth]")
    const items = node.items.flatMap((child, i) => {
      const next = i === at ? go(child, depth + 1) : child

      return next === null ? [] : [next]
    })

    return { ...node, items }
  }

  const updated = go(root, 0)

  // Only an empty `position` hands `fn` the root itself, and every caller keeps it a group there.
  if (updated !== null && updated.kind !== "group")
    throw new TypeError("the root must stay a group")

  return tidy(updated)
}

/** Drop emptied groups; a nested group of one (not negated) becomes its item. */
function tidy(root: Group | null): Group {
  if (!root) return emptyRoot()

  const fix = (node: Condition): Condition | null => {
    if (node.kind !== "group") return node

    const items = fixedItems(node.items, fix)

    if (items.length === 0) return null

    if (items.length === 1 && !node.negated) return defined(items[0], "items[0]")

    return { ...node, items }
  }
  const items = fixedItems(root.items, fix)
  // The root stays a group; a root of one nested group takes that group's place.
  const only = items[0]

  if (items.length === 1 && only?.kind === "group" && !only.negated && !root.negated) return only

  return { ...root, items }
}

/** `items` through `fix`, dropping the ones it empties. */
function fixedItems(
  items: readonly Condition[],
  fix: (node: Condition) => Condition | null,
): Condition[] {
  return items.flatMap((item) => {
    const fixed = fix(item)

    return fixed === null ? [] : [fixed]
  })
}

interface ReplaceRuleInput {
  root: Group
  position: Position
  rule: Rule
}

/** The root with the item at `position` replaced by `rule`. */
export function replaceRule({ root, position, rule }: ReplaceRuleInput): Group {
  return update({ root, position, fn: () => rule })
}

/** The root without the item at `position` (emptied groups dropped). */
export function removeAt(root: Group, position: Position): Group {
  return update({ root, position, fn: () => null })
}

interface SetJoinInput {
  root: Group
  position: Position
  join: Group["join"]
}

/** Set the join (and/or) of the group at `position` (`[]` is the root). */
export function setJoin({ root, position, join }: SetJoinInput): Group {
  if (position.length === 0) return { ...root, join }

  return update({ root, position, fn: (c) => (c.kind === "group" ? { ...c, join } : c) })
}

interface AddRowInput {
  root: Group
  position: Position
  join: Group["join"]
}

/** "+ and" / "+ or" on the group at `position`: a new empty row, placed as the header explains. */
export function addRow({ root, position, join }: AddRowInput): Group {
  const group = itemAt(root, position)

  if (!group || group.kind !== "group") return root

  const row = emptyRule()

  // A negated group takes no new rows inside: `!(a)` + and → `!(a) && …`, not `!(a && …)`.
  if (!group.negated && (group.items.length <= 1 || group.join === join)) {
    const grown: Group = { ...group, join, items: [...group.items, row] }

    return position.length === 0 ? grown : update({ root, position, fn: () => grown })
  }

  if (position.length === 0) {
    // `a and b`, + or → `(a and b) or …`.
    return { kind: "group", join, negated: false, items: [{ ...group }, row] }
  }

  const parentPosition = position.slice(0, -1)
  const parent = itemAt(root, parentPosition)
  const at = defined(position[position.length - 1], "position[position.length - 1]")

  // The group at `position` was reached through its parent, so the parent is a group.
  if (parent?.kind !== "group") return root

  if (parent.join === join) {
    const items = [...parent.items]

    items.splice(at + 1, 0, row)
    const grown: Group = { ...parent, items }

    return parentPosition.length === 0
      ? { ...root, ...grown }
      : update({ root, position: parentPosition, fn: () => grown })
  }

  return update({
    root,
    position,
    fn: (c) => ({ kind: "group", join, negated: false, items: [c, row] }),
  })
}

/** A root with one empty row: what "+ add a condition" does on an optional, empty condition. */
export function firstRow(): Group {
  return { kind: "group", join: "and", negated: false, items: [emptyRule()] }
}
