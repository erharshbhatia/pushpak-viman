/**
 * Values the flow already compares against, offered while an author types a value to compare or
 * set. Provided once by the editor environment; outside it there are none (free text only).
 */
import { createContext, useContext } from "react"

/** The values offered as suggestions; the editor environment provides them. */
export const ValueSuggestions = createContext<readonly string[]>([])

/** The suggestions in scope (none outside the editor environment). */
export function useValueSuggestions(): readonly string[] {
  return useContext(ValueSuggestions)
}

/** A native dropdown of suggestions for the input whose `list` is `id`; free text still works. */
export function SuggestionList({ id, values }: { id: string; values: readonly string[] }) {
  if (values.length === 0) return null

  return (
    <datalist id={id}>
      {values.map((v) => (
        <option key={v} value={v}>
          {v}
        </option>
      ))}
    </datalist>
  )
}
