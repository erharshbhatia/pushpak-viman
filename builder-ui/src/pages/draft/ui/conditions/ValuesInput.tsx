/** The values of "is one of": checkboxes for a fixed set, else a comma-separated box. */
import { useId, useState } from "react"

import type { Rule } from "@/entities/flow"
import { enumValues, literalFor, literalText, NUMBER_TEXT } from "@/entities/flow"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"

import { SuggestionList, useValueSuggestions } from "./value-suggestions"

/** The value cell of "is one of". */
export function ValuesInput({
  rule,
  type,
  labels,
  id,
  onRule,
}: {
  rule: Extract<Rule, { kind: "in" }>
  type: string | null
  labels?: Readonly<Record<string, string>> | undefined
  id: string
  onRule: (rule: Rule) => void
}) {
  const current = rule.values.map(literalText)
  const [draft, setDraft] = useState(() => current.join(", "))
  const labelId = useId()
  const listId = useId()
  const suggestions = useValueSuggestions()

  const values = enumValues(type)

  if (values) {
    const extra = current.filter((v) => !values.includes(v))

    return (
      <fieldset
        className="condition-values m-0 min-w-0 border-0 p-0"
        aria-labelledby={labelId}
        data-testid={`${id}-value`}
      >
        <span id={labelId} hidden>
          values
        </span>
        {[...values, ...extra].map((v) => (
          <label key={v} className={values.includes(v) ? undefined : "check error"}>
            <Checkbox
              checked={current.includes(v)}
              onCheckedChange={(on) => {
                const next = on ? [...current, v] : current.filter((c) => c !== v)

                onRule({ ...rule, values: next.map((t) => literalFor({ type, text: t })) })
              }}
            />
            {labels?.[v] ?? v}
          </label>
        ))}
      </fieldset>
    )
  }

  // A value with a comma or edge spaces can't round-trip through one comma-separated box.
  if (current.some((v) => v.includes(",") || v !== v.trim())) {
    return (
      <span className="text-text-tertiary" data-testid={`${id}-value`}>
        {current.map((v) => `“${v}”`).join(", ")} (edit as expression to change)
      </span>
    )
  }

  const typed = splitValues(draft)

  if (
    typed.join("\u0000") !== current.join("\u0000") &&
    !(typed.length === 0 && current.length === 0)
  ) {
    // Changed outside this box (undo, a reorder): show the stored values.
    setDraft(current.join(", "))
  }

  const badNumber = rule.values.some((v) => v.kind === "number" && !NUMBER_TEXT.test(v.text))

  return (
    <>
      <Input
        className="min-w-32 flex-1 font-regular"
        aria-label="values, separated by commas"
        list={listId}
        value={draft}
        placeholder="A, B, C"
        data-testid={`${id}-value`}
        onChange={(e) => {
          setDraft(e.target.value)
          const parts = splitValues(e.target.value)

          onRule({
            ...rule,
            values: parts.map((t, i) => literalFor({ type, text: t, previous: rule.values[i] })),
          })
        }}
      />
      <SuggestionList id={listId} values={suggestions} />
      {badNumber && (
        <span className="text-xs leading-xs text-danger-text">
          enter numbers, separated by commas
        </span>
      )}
    </>
  )
}

function splitValues(text: string): string[] {
  return text.split(",").flatMap((part) => {
    const trimmed = part.trim()

    return trimmed !== "" ? [trimmed] : []
  })
}
