/**
 * A saved-field picker: the values that may be read here (saved items and their fields, inputs,
 * the conversation, node-local names) in words, grouped by saved item and filtered to the
 * expected type when it is known, with "show all" for the rest. No free typing: a path is
 * picked, never typed.
 */
import { useMemo, useState } from "react"

import type { ScopeEntry } from "@/entities/flow"
import { typeIndex } from "@/entities/flow"
import { Checkbox } from "@/shared/ui/checkbox"

import { useEditorEnv } from "../../model/editors/env"
import { scopeVocabulary, useWordedScope } from "../../model/editors/scope"
import { withFirstItemFields } from "../../model/values/first-item"
import { typeFits } from "../../model/values/value-mode"
import { FieldPicker as ScopePicker } from "../conditions/FieldPicker"

/**
 * What a value may read at the edited node, in the catalog's words, each field marked with
 * whether it is saved before the node; parameters have their own way of giving a value.
 */
export function useScope(locals: readonly string[] = []): ScopeEntry[] {
  const scope = useWordedScope(locals)
  const env = useEditorEnv()

  return useMemo(
    () =>
      withFirstItemFields(
        scope.filter((s) => s.origin !== "params"),
        typeIndex(env.spec, scopeVocabulary(env.catalog)),
      ),
    [scope, env.spec, env.catalog],
  )
}

/** A saved-field select filtered to the expected type, with "show all" for the rest. */
export function FieldPicker({
  id,
  value,
  onChange,
  expectedType,
  locals,
  testId,
  ariaLabel,
}: {
  id: string
  value: string
  onChange: (path: string) => void
  expectedType?: string | null | undefined
  locals?: readonly string[]
  testId?: string | undefined
  ariaLabel?: string
}) {
  const scope = useScope(locals)
  const [all, setAll] = useState(false)
  const fitting = scope.filter((s) => typeFits({ found: s.type, expected: expectedType }))
  const shown = all || !expectedType ? scope : fitting
  const hidden = scope.length - fitting.length

  return (
    <div className="field-picker">
      <ScopePicker
        id={id}
        value={value}
        fields={shown}
        label={ariaLabel ?? "saved field"}
        testId={testId ?? `${id}-field`}
        placeholder="— pick a saved value —"
        onChange={onChange}
      />
      {expectedType && hidden > 0 && (
        <label className="inline-flex items-center gap-2 text-xs leading-xs text-text-tertiary">
          <Checkbox checked={all} onCheckedChange={setAll} /> show values of another kind too (
          {hidden})
        </label>
      )}
    </div>
  )
}

/** The declared type of a path in scope, or null. */
export function useTypeOf(locals: readonly string[] = []): (path: string) => string | null {
  const scope = useScope(locals)

  return (path: string) => scope.find((s) => s.path === path)?.type ?? null
}
