/**
 * The field picker of the condition builder, the split ("value of a field"), the rules and the
 * value inputs: a select of the fields that may be read here, grouped by the saved item they
 * belong to and shown in words ("ECC case › Stage") when the scope carries labels
 * (`@/entities/flow/model/scope-words`), never as a path. Fields the conversation has not saved
 * before this step are left out until "More fields…" is picked; fields saved on only some
 * paths say so. The stored value stays the path; a value the scope doesn't know stays
 * selectable, marked "(not found)".
 */
import { useState } from "react"

import { fieldLabel } from "@/entities/flow"
import type { ScopeEntry } from "@/entities/flow"
import { OptionSelect, type SelectEntry } from "@/shared/ui/option-select"

import { optionText, pickerGroups } from "../../model/conditions/picker-groups"

const OTHER = "\u0000other"
const MORE = "\u0000more"

/** A select of the fields a condition may read, grouped by what they belong to. */
export function FieldPicker({
  value,
  fields,
  onChange,
  label,
  testId,
  only,
  localLabel,
  onOther,
  id,
  placeholder,
}: {
  value: string
  fields: readonly ScopeEntry[]
  onChange: (path: string) => void
  label: string
  testId: string
  only?: ScopeEntry["origin"]
  /** The group label of `local` entries ("Each item" inside "has an item where"). */
  localLabel?: string | undefined
  /** Offers "another field of the item…"; called when it is picked. */
  onOther?: (() => void) | undefined
  id?: string | undefined
  placeholder?: string | undefined
}) {
  const [more, setMore] = useState(false)
  const scoped = only ? fields.filter((f) => f.origin === only) : fields
  const hidden = scoped.filter((f) => f.availability === "never" && f.path !== value)
  const hiddenSet = new Set(hidden)
  const shown = more ? scoped : scoped.filter((f) => !hiddenSet.has(f))
  const groups = pickerGroups(shown, localLabel)
  const known = value === "" || scoped.some((f) => f.path === value)

  const options: SelectEntry[] = [
    {
      value: "",
      label: placeholder ?? (only === "params" ? "— pick a setting —" : "— pick a field —"),
    },
  ]

  if (!known) options.push({ value, label: `${fieldLabel(value)} (not found)` })

  for (const g of groups) {
    options.push({
      group: g.label,
      options: g.entries.map((f) => ({
        value: f.path,
        label: `${optionText(f)}${f.availability === "never" ? " (not saved before this step)" : ""}`,
      })),
    })
  }

  if (onOther) options.push({ value: OTHER, label: "another field of the item…" })

  if (!more && hidden.length > 0) {
    options.push({
      value: MORE,
      label: `More fields (${hidden.length} not saved before this step)…`,
    })
  }

  return (
    <OptionSelect
      className="max-w-full min-w-0 font-regular"
      id={id}
      aria-label={label}
      value={value}
      data-testid={testId}
      options={options}
      onValueChange={(next) => {
        if (next === OTHER && onOther) onOther()
        else if (next === MORE) setMore(true)
        else onChange(next)
      }}
    />
  )
}
