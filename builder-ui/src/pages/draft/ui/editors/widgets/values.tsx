/**
 * Field widgets over the value inputs of `ui/values`: a CEL value with modes,
 * HANDOFF reason codes as tags, the ACT duplicate-prevention key (automatic), model budgets
 * with small / medium / large presets, and a confidence slider in %.
 */
import { numberValue, textOf, yamlPathOf } from "@/entities/flow"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import type { FieldOf, WidgetProps } from "../../../model/editors/types"
import { IdempotencyKeyInput } from "../../values/IdempotencyKeyInput"
import { ReasonCodesInput } from "../../values/ReasonCodesInput"
import { ValueInput } from "../../values/ValueInput"
import { testIdOf, useFieldInfo } from "./simple"

/** A value typed in the editor's value modes (text, number, field, formula). */
export function ValueWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"value">>) {
  const env = useEditorEnv()

  return (
    <ValueInput
      id={inputId}
      value={value}
      onChange={onChange}
      yamlPath={yamlPathOf(env.nodeId, path)}
      locals={field.locals ?? []}
      expectedType={field.expectedType}
      modes={field.modes}
      testId={testIdOf(path)}
      ariaLabel={field.label}
    />
  )
}

/** Reason codes, typed in words or picked from those used before. */
export function ReasonCodesWidget({
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"reasonCodes">>) {
  const env = useEditorEnv()

  return (
    <ReasonCodesInput
      id={inputId}
      value={value}
      onChange={onChange}
      yamlPath={yamlPathOf(env.nodeId, path)}
      testId={testIdOf(path)}
    />
  )
}

/** The duplicate prevention key of an action. */
export function IdempotencyKeyWidget({
  value,
  onChange,
  path,
  inputId,
  scope,
}: WidgetProps<FieldOf<"idempotencyKey">>) {
  const env = useEditorEnv()

  return (
    <IdempotencyKeyInput
      id={inputId}
      value={value}
      onChange={onChange}
      yamlPath={yamlPathOf(env.nodeId, path)}
      testId={testIdOf(path)}
      scope={scope}
    />
  )
}

const SIZES = ["small", "medium", "large"] as const

/** A model budget: a number, with small / medium / large presets (medium suggested). */
export function BudgetWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"budget">>) {
  const info = useFieldInfo(path)
  const text = textOf(value)
  const size = SIZES.find((s) => field.presets[s] === value)

  return (
    <div className="budget">
      <div className="flex flex-wrap items-center gap-2">
        <ToggleGroup
          variant="outline"
          size="sm"
          aria-label={`${field.label} size`}
          value={size ? [size] : []}
          onValueChange={(next) => {
            const picked = SIZES.find((s) => next.includes(s))

            if (picked) onChange(field.presets[picked])
          }}
        >
          {SIZES.map((s) => (
            <ToggleGroupItem key={s} value={s} data-testid={`${testIdOf(path)}-${s}`}>
              {s} ({field.presets[s].toLocaleString()})
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <Input
          className="w-32 font-regular"
          id={inputId}
          type="number"
          step={1}
          min={info.minimum ?? 1}
          value={text}
          aria-label={`${field.label} (${field.unit})`}
          data-testid={testIdOf(path)}
          onChange={(e) => onChange(numberValue(e.target.value, value))}
        />
        <span className="text-xs leading-xs text-text-tertiary">{field.unit}</span>
      </div>
      {text === "" && (
        <div className={look.note.warning}>
          not set: pick a size (medium, {field.presets.medium.toLocaleString()}, suits most)
        </div>
      )}
    </div>
  )
}

/** A 0–1 confidence as a % slider; empty means no minimum. */
export function ConfidenceWidget({
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"confidence">>) {
  const set = typeof value === "number"
  const percent = set ? Math.round(value * 100) : 0

  return (
    <div className="confidence">
      <div className="value-row">
        <input
          id={inputId}
          type="range"
          min={0}
          max={100}
          step={5}
          value={percent}
          aria-label="minimum confidence (%)"
          aria-valuetext={set ? `${percent}%` : "no minimum"}
          data-testid={testIdOf(path)}
          onChange={(e) => onChange(Number(e.target.value) / 100)}
        />
        <strong data-testid={`${testIdOf(path)}-percent`}>
          {set ? `${percent}%` : "no minimum"}
        </strong>
        {set && (
          <Button variant="link" size="sm" onClick={() => onChange(undefined)}>
            clear
          </Button>
        )}
      </div>
      <div className="text-xs leading-xs text-text-tertiary">
        {set
          ? `Answers the model is less than ${percent}% sure of follow the low-confidence edge.`
          : "Every answer is accepted, however unsure the model is."}
      </div>
    </div>
  )
}
