/**
 * The type builder: wherever a type is typed (context slots, local types,
 * interface fields, policy outputs, AGENT outputs, COLLECT slots) the author picks a base type
 * from a dropdown (primitives, the graph's local types, the catalog's named types, or "one
 * of…" for an enum), ticks "list of", and enters enum values as chips. It writes the same type
 * syntax the document stores; a type it cannot show (`map<…>`) stays editable as text.
 */
import { XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { OptionSelect, type SelectEntry } from "@/shared/ui/option-select"

import {
  ENUM_BASE,
  isEnumValue,
  parseTypeExpr,
  PRIMITIVE_TYPES,
  printTypeExpr,
  type TypeModel,
} from "../../model/types/type-expr"

/** A type expression, the named types to offer and where to write it. */
export interface TypeBuilderProps {
  value: string
  onChange: (value: string) => void
  /** Named types to offer (`local.*`, catalog `ns.Type`); primitives are always offered. */
  namedTypes: readonly string[]
  /** Offer only these named types (EXTRACT's schema: local types only). */
  namedOnly?: boolean
  ariaLabel?: string
  testId?: string
  id?: string
}

/** Builds a type from parts: a base, its values and whether it is a list. */
export function TypeBuilder({
  value,
  onChange,
  namedTypes,
  namedOnly,
  ariaLabel = "type",
  testId,
  id,
}: TypeBuilderProps) {
  const model = parseTypeExpr(value)
  const [asText, setAsText] = useState(model === null)
  const [chip, setChip] = useState("")

  if (asText || model === null) {
    return (
      <span className="type-builder" data-testid={testId}>
        <Input
          id={id}
          className="min-w-40 flex-1 font-mono text-sm font-regular"
          aria-label={ariaLabel}
          data-testid={testId ? `${testId}-text` : undefined}
          value={value}
          spellCheck={false}
          onChange={(e) => onChange(e.target.value)}
        />
        {model !== null && (
          <Button variant="outline" size="sm" onClick={() => setAsText(false)}>
            builder
          </Button>
        )}
      </span>
    )
  }

  const write = (next: Partial<TypeModel>) => onChange(printTypeExpr({ ...model, ...next }))
  const bases = [...(namedOnly ? [] : [...PRIMITIVE_TYPES]), ...namedTypes]
  const known = model.base === "" || model.base === ENUM_BASE || bases.includes(model.base)
  const addChip = () => {
    const values = chip.split(/[\s,]+/).flatMap((raw) => {
      const v = raw.trim()

      return v !== "" && isEnumValue(v) && !model.enumValues.includes(v) ? [v] : []
    })

    if (values.length > 0) write({ enumValues: [...model.enumValues, ...values] })

    setChip("")
  }
  const baseOptions: SelectEntry[] = [{ value: "", label: "— type —" }]

  if (!known) baseOptions.push({ value: model.base, label: `${model.base} (unknown)` })

  if (!namedOnly) {
    baseOptions.push({
      group: "Basic",
      options: [
        ...PRIMITIVE_TYPES.map((t) => ({ value: t, label: t })),
        { value: ENUM_BASE, label: "one of… (enum)" },
      ],
    })
  }

  if (namedTypes.length > 0) {
    baseOptions.push({
      group: "Named types",
      options: namedTypes.map((t) => ({ value: t, label: t })),
    })
  }

  return (
    <span className="type-builder" data-testid={testId}>
      <OptionSelect
        className="min-w-0 font-regular"
        id={id}
        aria-label={ariaLabel}
        data-testid={testId ? `${testId}-base` : undefined}
        value={model.base}
        options={baseOptions}
        onValueChange={(base) =>
          write({
            base,
            enumValues: base === ENUM_BASE ? model.enumValues : [],
          })
        }
      />
      {!namedOnly && (
        <label className="inline-flex items-center gap-2 text-sm text-text">
          <Checkbox
            aria-label={`${ariaLabel} list of`}
            data-testid={testId ? `${testId}-list` : undefined}
            checked={model.list}
            onCheckedChange={(on) => write({ list: on })}
          />{" "}
          list of
        </label>
      )}
      {model.base === ENUM_BASE && (
        <span className="chips" data-testid={testId ? `${testId}-enum` : undefined}>
          {model.enumValues.map((v) => (
            <span key={v} className="chip">
              {v}{" "}
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Remove ${v}`}
                onClick={() => write({ enumValues: model.enumValues.filter((x) => x !== v) })}
              >
                <XIcon aria-hidden="true" />
              </Button>
            </span>
          ))}
          <Input
            className="w-40 font-mono text-sm font-regular"
            aria-label={`${ariaLabel} enum value`}
            data-testid={testId ? `${testId}-enum-add` : undefined}
            placeholder="VALUE, Enter"
            value={chip}
            onChange={(e) => setChip(e.target.value)}
            onBlur={addChip}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === ",") {
                e.preventDefault()
                addChip()
              }
            }}
          />
          {chip !== "" && !chip.split(/[\s,]+/).every((v) => v === "" || isEnumValue(v)) && (
            <span className="text-xs leading-xs text-danger-text">
              values are letters, digits and _
            </span>
          )}
        </span>
      )}
      <Button
        variant="outline"
        size="sm"
        title="Edit the type as text"
        onClick={() => setAsText(true)}
      >
        text
      </Button>
    </span>
  )
}
