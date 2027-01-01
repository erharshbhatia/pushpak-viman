/** "Is within …% of": the percent and the compared value, each a number, a field or a parameter. */
import { useState } from "react"

import type { Operand, Rule, ScopeEntry } from "@/entities/flow"
import { literalText, NUMBER_TEXT } from "@/entities/flow"
import { isOneOf } from "@/shared/lib/guards"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { SOURCES, sourceOf, type Source } from "../../model/conditions/source"
import { FieldPicker } from "./FieldPicker"

function NumberOrParam({
  value,
  fields,
  label,
  testId,
  allowFields,
  onChange,
}: {
  value: Operand | null
  fields: readonly ScopeEntry[]
  label: string
  testId: string
  allowFields: boolean
  onChange: (operand: Operand | null) => void
}) {
  const [chosen, setChosen] = useState<Source | null>(null)
  const source = sourceOf(value) ?? chosen ?? (allowFields ? "field" : "value")
  const text = value?.kind === "literal" ? literalText(value.literal) : ""

  return (
    <>
      <OptionSelect
        className="max-w-full min-w-0 font-regular"
        aria-label={`${label}: how to give it`}
        value={source}
        data-testid={`${testId}-source`}
        options={[
          { value: "value", label: "a number" },
          ...(allowFields ? [{ value: "field", label: "a field" }] : []),
          { value: "param", label: "a parameter" },
        ]}
        onValueChange={(next) => {
          if (!isOneOf(SOURCES, next)) return

          setChosen(next)
          onChange(null)
        }}
      />
      {source === "value" ? (
        <Input
          className="w-28 font-regular"
          aria-label={label}
          inputMode="decimal"
          value={text}
          placeholder="number"
          data-testid={testId}
          onChange={(e) =>
            onChange(
              e.target.value === ""
                ? null
                : { kind: "literal", literal: { kind: "number", text: e.target.value.trim() } },
            )
          }
        />
      ) : (
        <FieldPicker
          value={value?.kind === "path" ? value.path : ""}
          fields={source === "param" ? fields : fields.filter((f) => f.origin !== "params")}
          only={source === "param" ? "params" : undefined}
          label={label}
          testId={testId}
          onChange={(path) => onChange(path ? { kind: "path", path } : null)}
        />
      )}
      {source === "value" && text !== "" && !NUMBER_TEXT.test(text) && (
        <span className="text-xs leading-xs text-danger-text">enter a number</span>
      )}
    </>
  )
}

/** The value cell of "is within …% of": the percent and the compared value. */
export function WithinInput({
  rule,
  fields,
  id,
  onRule,
}: {
  rule: Extract<Rule, { kind: "within" }>
  fields: readonly ScopeEntry[]
  id: string
  onRule: (rule: Rule) => void
}) {
  return (
    <>
      <NumberOrParam
        value={rule.pct}
        fields={fields}
        label="percent"
        testId={`${id}-pct`}
        allowFields={false}
        onChange={(pct) => onRule({ ...rule, pct })}
      />
      <span className="text-text-tertiary">% of</span>
      <NumberOrParam
        value={rule.other}
        fields={fields}
        label="compared with"
        testId={`${id}-value`}
        allowFields
        onChange={(other) => onRule({ ...rule, other })}
      />
    </>
  )
}
