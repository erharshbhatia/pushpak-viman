/**
 * The field picker's groups and option words: the scope's fields grouped by the saved item they
 * belong to (or where they come from), fields saved on every path first. Pure: no React.
 */
import { fieldLabel, typeHint } from "@/entities/flow"
import type { ScopeEntry } from "@/entities/flow"

const ORIGIN_LABEL = {
  context: "Saved data",
  params: "Settings",
  input: "Given to this flow",
  "built-in": "From the conversation",
  local: "This step",
} as const satisfies Record<ScopeEntry["origin"], string>

/** Fields saved on every path sort first, within each group. */
function order(f: ScopeEntry): number {
  return f.availability === "sometimes" ? 1 : 0
}

/** How a field reads in a picker: its label (with a note when only some paths save it). */
export function optionText(entry: ScopeEntry): string {
  const name = entry.label ?? `${fieldLabel(entry.path)} · ${typeHint(entry.type)}`

  return entry.availability === "sometimes" ? `${name} (only on some paths)` : name
}

/** The picker group a field shows under. */
function groupLabel(f: ScopeEntry, localLabel: string | undefined): string {
  if (f.origin === "local" && localLabel) return localLabel

  if (f.origin === "context" && !f.group) return ORIGIN_LABEL.context

  return f.group ?? ORIGIN_LABEL[f.origin]
}

/** The scope's fields in picker groups, in first-seen order. */
export function pickerGroups(
  fields: readonly ScopeEntry[],
  localLabel?: string,
): { label: string; entries: ScopeEntry[] }[] {
  const groups = new Map<string, ScopeEntry[]>()

  for (const f of fields) {
    const label = groupLabel(f, localLabel)
    const list = groups.get(label) ?? []

    if (!groups.has(label)) groups.set(label, list)

    list.push(f)
  }

  return [...groups.entries()].map(([label, entries]) => ({
    label,
    entries: entries.toSorted((a, b) => order(a) - order(b)),
  }))
}
