/** Literal inputs for a standalone reusable-part test; absent/null input keeps caller mode. */
import { useState, type ReactNode } from "react"

import { inputFields, type InputField } from "@/entities/scenario"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"

import { put } from "../../model/tests/forms"
import { Field, NumberInput, RemoveButton, Select, TextInput } from "../settings/widgets"
import { JsonField } from "./JsonField"

/** The inputs a reusable part's test starts with, one control per input. */
export function ScenarioInputs({
  spec,
  value,
  onChange,
}: {
  spec: JsonObject
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
}) {
  const standalone = value !== undefined && value !== null
  const inputs = asObject(value)
  const fields = inputFields(spec)
  const known = new Set(fields.map((field) => field.name))
  const [json, setJson] = useState(false)

  return (
    <fieldset
      className="m-0 flex min-w-0 flex-col items-start gap-3 rounded-lg border border-border px-4 pt-2 pb-4 *:w-full"
      data-testid="scenario-inputs"
    >
      <legend className="px-1.5 text-sm leading-xs font-semibold text-text">Starting inputs</legend>
      <Field label="Run this reusable part">
        <Select
          ariaLabel="Test start mode"
          value={standalone ? "standalone" : "caller"}
          options={["standalone", "caller"]}
          labels={{
            standalone: "Directly, with these inputs",
            caller: "Through a calling workflow",
          }}
          onChange={(mode) => onChange(mode === "standalone" ? {} : undefined)}
        />
      </Field>
      {standalone ? (
        <>
          <p className="m-0 text-sm leading-sm text-text-tertiary">
            The test starts this part automatically. Its script begins after that start.
          </p>
          <Button variant="ghost" size="sm" className="w-fit!" onClick={() => setJson((v) => !v)}>
            {json ? "Use input fields" : "Edit inputs as JSON"}
          </Button>
          {json ? (
            <JsonField ariaLabel="scenario inputs JSON" value={inputs} onChange={onChange} />
          ) : (
            <>
              {fields.map((field) => (
                <InputValue
                  key={field.name}
                  field={field}
                  value={inputs[field.name]}
                  onChange={(next) =>
                    onChange(put({ object: inputs, key: field.name, value: next }))
                  }
                />
              ))}
              {Object.entries(inputs).flatMap(([name, raw]) =>
                known.has(name)
                  ? []
                  : [
                      <Field
                        key={name}
                        label={name}
                        help="Not declared by this part; kept unchanged."
                        group
                      >
                        <JsonField
                          ariaLabel={`Input ${name} JSON`}
                          value={raw}
                          onChange={(next) =>
                            onChange(put({ object: inputs, key: name, value: next }))
                          }
                        />
                        <RemoveButton
                          label={`Omit input ${name}`}
                          onClick={() =>
                            onChange(put({ object: inputs, key: name, value: undefined }))
                          }
                        />
                      </Field>,
                    ],
              )}
              {fields.length === 0 && (
                <p className="m-0 text-sm leading-sm text-text-tertiary">
                  This part declares no inputs.
                </p>
              )}
            </>
          )}
        </>
      ) : (
        <p className="m-0 text-sm leading-sm text-text-tertiary">
          Start a stored calling workflow in the script. That workflow supplies this part's inputs.
        </p>
      )}
    </fieldset>
  )
}

function initialValue(field: InputField): JsonValue {
  switch (field.widget.kind) {
    case "bool":
      return false
    case "number":
      return 0
    case "enum":
      return field.widget.values[0] ?? ""
    case "json":
      return field.type.startsWith("list<") ? [] : {}
    case "text":
      return ""
    default:
      return unreachable(field.widget)
  }
}

interface ScalarControlInput {
  widget: InputField["widget"]
  label: string
  value: JsonValue
  onChange: (value: JsonValue | undefined) => void
}

/** The control for a scalar input whose value has its widget's type (text, number, yes/no, enum). */
function scalarControl({ widget, label, value, onChange }: ScalarControlInput): ReactNode {
  if (widget.kind === "bool")
    return (
      <Checkbox
        aria-label={label}
        checked={value === true}
        onCheckedChange={(checked) => onChange(checked)}
      />
    )

  if (widget.kind === "number" && typeof value === "number")
    return <NumberInput ariaLabel={label} value={value} onChange={onChange} />

  if (widget.kind === "enum" && typeof value === "string")
    return (
      <Select
        ariaLabel={label}
        value={value}
        options={widget.values}
        allowEmpty
        onChange={onChange}
      />
    )

  return typeof value === "string" ? (
    <TextInput ariaLabel={label} value={value} onChange={onChange} />
  ) : null
}

function InputValue({
  field,
  value,
  onChange,
}: {
  field: InputField
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
}) {
  const [json, setJson] = useState(false)
  const label = `Input ${field.name}`
  const widget = field.widget
  const scalar =
    (widget.kind === "bool" && typeof value === "boolean") ||
    (widget.kind === "number" && typeof value === "number") ||
    ((widget.kind === "text" || widget.kind === "enum") && typeof value === "string")

  return (
    <Field label={field.name} help={{ required: field.required, description: field.type }} group>
      {value === undefined ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm leading-sm text-text-tertiary">
            {field.required ? "Required input not supplied. " : "Not supplied. "}
          </span>
          <Button variant="outline" size="sm" onClick={() => onChange(initialValue(field))}>
            Supply {field.name}
          </Button>
        </div>
      ) : (
        <>
          {json || !scalar ? (
            <JsonField ariaLabel={`${label} JSON`} value={value} onChange={onChange} />
          ) : (
            scalarControl({ widget, label, value, onChange })
          )}
          {scalar && (
            <Button variant="ghost" size="sm" className="w-fit!" onClick={() => setJson((v) => !v)}>
              {json ? "Use field" : "Edit as JSON"}
            </Button>
          )}
          <RemoveButton label={`Omit input ${field.name}`} onClick={() => onChange(undefined)} />
        </>
      )}
    </Field>
  )
}
