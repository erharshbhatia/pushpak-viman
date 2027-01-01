import { useId } from "react"

import type { InputField, InputValues } from "@/entities/scenario"
import { cn } from "@/shared/lib/cn"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import { error as errorText, muted, small } from "../chat-look"
import { fieldLabel } from "./setup-look"

/**
 * A subgraph runs through a generated harness root: the author gives its `interface.inputs`,
 * one typed widget each, or runs it through a stored caller that pins it.
 */
export function SubgraphInputs({
  fields,
  values,
  errors,
  onChange,
  callers,
  via,
  onVia,
  pinnedRef,
}: {
  fields: readonly InputField[]
  values: InputValues
  errors: Record<string, string>
  onChange: (values: InputValues) => void
  callers: string[] | null
  via: string
  onVia: (via: string) => void
  pinnedRef: string | null
}) {
  const viaId = useId()
  const set = (name: string, value: string | boolean) => onChange({ ...values, [name]: value })

  return (
    <fieldset
      className="flex flex-col gap-3 rounded-md border border-border px-4 pt-2 pb-4"
      data-testid="preview-inputs"
    >
      <legend className="px-1 text-sm leading-[18px] font-semibold text-text">
        Subgraph inputs
      </legend>
      <p className={small}>
        A subgraph has no intents, so the preview runs it from a generated harness root with these
        inputs (graph constants, not facts), then shows its outcome and outputs.
      </p>
      {fields.length === 0 && (
        <p className="text-sm leading-sm text-text-tertiary">This subgraph declares no inputs.</p>
      )}
      {fields.map((field) => (
        <InputRow
          key={field.name}
          field={field}
          value={values[field.name]}
          error={errors[field.name]}
          disabled={via !== ""}
          onChange={(v) => set(field.name, v)}
        />
      ))}
      <label htmlFor={viaId} className={cn(fieldLabel, "flex flex-col gap-1.5")}>
        Run via a caller
        <OptionSelect
          id={viaId}
          aria-label="Via caller"
          className="w-full font-regular"
          value={via}
          options={[
            { value: "", label: "No: the harness root, with the inputs above" },
            ...(callers ?? []).map((ref) => ({ value: ref, label: ref })),
          ]}
          onValueChange={onVia}
          disabled={callers === null}
        />
      </label>
      {callers !== null && callers.length === 0 && (
        <p className={small}>
          No stored root version pins {pinnedRef ?? "this subgraph"}, so it runs through the harness
          only.
        </p>
      )}
      {via && (
        <p className={small}>
          {via} routes the conversation and calls this subgraph with its own inputs; the inputs
          above are not used.
        </p>
      )}
    </fieldset>
  )
}

function InputRow({
  field,
  value,
  error,
  disabled,
  onChange,
}: {
  field: InputField
  value: string | boolean | undefined
  error: string | undefined
  disabled: boolean
  onChange: (value: string | boolean) => void
}) {
  const label = `Input ${field.name}`
  const { widget } = field
  let control

  if (widget.kind === "bool")
    control = (
      <Checkbox
        aria-label={label}
        checked={value === true}
        disabled={disabled}
        onCheckedChange={(checked) => onChange(checked)}
      />
    )
  else if (widget.kind === "enum")
    control = (
      <OptionSelect
        aria-label={label}
        value={typeof value === "string" ? value : ""}
        disabled={disabled}
        className="w-full font-regular"
        options={[
          { value: "", label: field.required ? "Pick one" : "Not given" },
          ...widget.values.map((v) => ({ value: v, label: v })),
        ]}
        onValueChange={onChange}
      />
    )
  else if (widget.kind === "json")
    control = (
      <Textarea
        aria-label={label}
        rows={2}
        placeholder={widget.hint}
        value={typeof value === "string" ? value : ""}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="min-h-0 font-regular"
      />
    )
  else
    control = (
      <Input
        aria-label={label}
        type={widget.kind === "number" ? "number" : "text"}
        step={widget.kind === "number" && !widget.integer ? "any" : undefined}
        placeholder={widget.kind === "text" ? widget.hint : undefined}
        value={typeof value === "string" ? value : ""}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="font-regular"
      />
    )

  return (
    <div
      className="grid grid-cols-[minmax(160px,max-content)_minmax(0,1fr)_max-content] items-center gap-2"
      data-testid={`preview-input-${field.name}`}
    >
      <span className="text-sm leading-sm text-text">
        <code className="font-mono text-xs">{field.name}</code>{" "}
        <span className={muted}>{field.type}</span>
        {field.required ? "" : <span className={muted}> (optional)</span>}
      </span>
      {control}
      {error && <span className={errorText}>{error}</span>}
    </div>
  )
}
