/**
 * A saved list of records (the accounts an identify step found) offers its first record's plain
 * fields straight in a value picker, so "the account's id" is one pick, not "first item" plus
 * a field step. The stored value is the plain path `ctx.<slot>[0].<field>`.
 * Pure; reads only the scope and the catalog's types, never a tenant's names.
 */
import { typeKind, humanise } from "@/entities/flow"
import type { ScopeEntry, WordedField } from "@/entities/flow"

const LIST_OF = /^list\s*<\s*(.+?)\s*>$/
const SLOT = /^ctx\.[A-Za-z_][A-Za-z0-9_]*$/
const PLAIN = new Set(["string", "number", "bool", "time", "enum"])

/** "Accounts" → "account" (the one record the list's first item is). */
function oneOf(words: string): string {
  const lower = words.charAt(0).toLowerCase() + words.slice(1)

  if (lower.endsWith("ies")) return `${lower.slice(0, -3)}y`

  return /[^s]s$/.test(lower) ? lower.slice(0, -1) : lower
}

/** `scope` plus, for each saved list of records, the first record's plain fields. */
export function withFirstItemFields(
  scope: readonly ScopeEntry[],
  types: ReadonlyMap<string, readonly WordedField[]>,
): ScopeEntry[] {
  const extra: ScopeEntry[] = []

  for (const entry of scope) {
    if (entry.origin !== "context" || !SLOT.test(entry.path)) continue

    const inner = LIST_OF.exec(entry.type ?? "")?.[1]
    const fields = inner ? types.get(inner) : undefined

    if (!fields) continue

    const subject = `First ${oneOf(entry.label ?? humanise(entry.path.slice(4)))}`

    for (const field of fields) {
      if (!PLAIN.has(typeKind(field.type))) continue

      const first: ScopeEntry = {
        path: `${entry.path}[0].${field.name}`,
        type: field.type,
        origin: "context",
        label: `${subject} › ${field.title?.trim() || humanise(field.name)}`,
      }

      if (entry.group) first.group = entry.group

      if (entry.availability) first.availability = entry.availability

      extra.push(first)
    }
  }

  return extra.length === 0 ? [...scope] : [...scope, ...extra]
}
