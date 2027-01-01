/**
 * A visible dropdown of known choices, with "Another…" for a new one (which then asks for a name).
 * Replaces the invisible datalist, so an author sees what exists before typing anything
 *. `fromWords` turns what is typed into the stored value.
 */
import { useState } from "react"

import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

const OTHER = "__other__"

/** The default `fromWords`: what was typed is the value. */
const asTyped = (words: string): string => words

/** Picks a listed value, or names another one in words. */
export function PickOrName({
  id,
  value,
  options,
  otherLabel,
  placeholder,
  testId,
  fromWords = asTyped,
  onChange,
}: {
  id: string
  value: string
  options: readonly { value: string; label: string }[]
  /** The "Another…" entry's text; null: only the listed choices (a stored value not listed is kept as one). */
  otherLabel: string | null
  placeholder: string
  testId: string
  fromWords?: (words: string) => string
  onChange: (value: string) => void
}) {
  const [naming, setNaming] = useState(false)
  // What was typed, kept as typed: `fromWords` may drop the space between two words.
  const [draft, setDraft] = useState(value)
  const closed = otherLabel === null
  const known = options.some((o) => o.value === value)
  const listed = closed && value !== "" && !known ? [...options, { value, label: value }] : options
  const typing = !closed && (naming || (value !== "" && !known))

  return (
    <>
      <OptionSelect
        className="w-full font-regular"
        id={id}
        data-testid={testId}
        value={typing ? OTHER : value}
        onValueChange={(next) => {
          if (next === OTHER) return setNaming(true)

          setNaming(false)
          onChange(next)
        }}
        options={[
          { value: "", label: "— pick —" },
          ...listed.map((o) => ({ value: o.value, label: o.label })),
          ...(closed ? [] : [{ value: OTHER, label: otherLabel }]),
        ]}
      />
      {typing && (
        <Input
          className="font-regular"
          aria-label={otherLabel ?? ""}
          value={naming ? draft : value}
          placeholder={placeholder}
          data-testid={`${testId}-new`}
          spellCheck={false}
          onChange={(e) => {
            setDraft(e.target.value)
            onChange(fromWords(e.target.value))
          }}
        />
      )}
    </>
  )
}
