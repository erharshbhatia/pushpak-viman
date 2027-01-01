/**
 * Leaf widgets: one per field kind that edits a single value. Each reads its value, shows it as
 * text or a choice, and writes back through `field-values.ts` conversions, so a cleared field and
 * an unchanged one stay what they were in the stored document. Pickers take their options from
 * the catalog (tools, types, subgraphs, event sources) and the working document (responses,
 * prompts, policies, ctx slots, outcomes); nothing here names a tenant or workflow.
 */
import { XIcon } from "@phosphor-icons/react"
import { useMemo } from "react"

import {
  durationVerb,
  celValue,
  intOrExprValue,
  numberValue,
  stringsOf,
  textOf,
  textValue,
  yamlPathOf,
  fieldInfo,
} from "@/entities/flow"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import { useEditorEnv } from "../../../model/editors/env"
import type { FieldOf, WidgetProps } from "../../../model/editors/types"
import { formatPath } from "../../../model/graph/session"
import { DurationInput } from "../../values/DurationInput"
import { FormulaReveal } from "../../values/FormulaReveal"
import { useLiveCheck } from "../env"
import { CelInput, CheckLine } from "./CelInput"

/** The test id of a field's widget, from its path. */
export function testIdOf(path: readonly (string | number)[]): string {
  return `field-${formatPath(path)}`
}

/** Metadata of this field from the node type's schema (required, default, options, bounds). */
export function useFieldInfo(path: readonly (string | number)[]) {
  const env = useEditorEnv()

  return useMemo(
    () => fieldInfo(env.catalog.schemas[env.nodeType], path),
    [env.catalog.schemas, env.nodeType, path],
  )
}

function placeholderOf(def: unknown, fallback = ""): string {
  if (def === undefined || def === null) return fallback

  return `default: ${typeof def === "string" ? def : JSON.stringify(def)}`
}

/** A text input with suggestions (free text allowed: a value may be declared later). */
export function Combo(props: {
  id: string
  value: string
  options: readonly { value: string; label?: string }[]
  onChange: (text: string) => void
  placeholder?: string
  testId?: string
}) {
  const listId = `${props.id}-options`

  return (
    <>
      <Input
        id={props.id}
        className="font-regular"
        list={listId}
        value={props.value}
        placeholder={props.placeholder}
        data-testid={props.testId}
        spellCheck={false}
        onChange={(e) => props.onChange(e.target.value)}
      />
      <datalist id={listId}>
        {props.options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </datalist>
    </>
  )
}

export function TextWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"text">>) {
  const info = useFieldInfo(path)

  return (
    <Input
      id={inputId}
      className="font-regular"
      value={textOf(value)}
      placeholder={field.placeholder ?? placeholderOf(info.default)}
      data-testid={testIdOf(path)}
      onChange={(e) => onChange(textValue(e.target.value, value))}
    />
  )
}

export function LongTextWidget({
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"longtext">>) {
  return (
    <Textarea
      id={inputId}
      className="min-h-0 font-regular"
      rows={3}
      value={textOf(value)}
      data-testid={testIdOf(path)}
      onChange={(e) => onChange(textValue(e.target.value, value))}
    />
  )
}

/** A number field (whole numbers when the field says so). */
export function NumberWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"number">>) {
  const info = useFieldInfo(path)

  return (
    <Input
      id={inputId}
      type="number"
      className="font-regular"
      step={field.integer ? 1 : "any"}
      min={info.minimum}
      max={info.maximum}
      value={textOf(value)}
      placeholder={placeholderOf(info.default)}
      data-testid={testIdOf(path)}
      onChange={(e) => onChange(numberValue(e.target.value, value))}
    />
  )
}

/** A checkbox; while unset it shows the schema's default. */
export function BooleanWidget({ value, onChange, path, inputId }: WidgetProps<FieldOf<"boolean">>) {
  const info = useFieldInfo(path)
  const checked = typeof value === "boolean" ? value : info.default === true

  return (
    <Checkbox
      id={inputId}
      checked={checked}
      data-testid={testIdOf(path)}
      onCheckedChange={(next) => onChange(next)}
    />
  )
}

export function EnumWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"enum">>) {
  const info = useFieldInfo(path)
  const options = field.options ?? info.options ?? []
  const current = textOf(value)

  return (
    <OptionSelect
      className="w-full font-regular"
      id={inputId}
      value={current}
      data-testid={testIdOf(path)}
      onValueChange={(next) => onChange(textValue(next, value))}
      options={[
        { value: "", label: placeholderOf(info.default, "—") },
        ...[...options, ...(current && !options.includes(current) ? [current] : [])].map((o) => ({
          value: o,
          label: o,
        })),
      ]}
    />
  )
}

/** Any of the field's listed values, as checkboxes. */
export function EnumListWidget({ field, value, onChange, path }: WidgetProps<FieldOf<"enumList">>) {
  const info = useFieldInfo(path)
  const options = field.options ?? info.options ?? []
  const selected = stringsOf(value)
  const defaults = stringsOf(info.default)
  const shown = value === undefined || value === null ? defaults : selected

  return (
    <div className="checks flex flex-wrap gap-x-3.5 gap-y-1.5" data-testid={testIdOf(path)}>
      {options.map((o) => (
        <label
          key={o}
          className="inline-flex cursor-pointer items-center gap-1.5 font-sans text-sm text-text"
        >
          <Checkbox
            checked={shown.includes(o)}
            onCheckedChange={(on) => {
              const next = on ? [...shown, o] : shown.filter((s) => s !== o)

              onChange(options.filter((x) => next.includes(x)))
            }}
          />{" "}
          {o}
        </label>
      ))}
    </div>
  )
}

/** A list of texts, one per row. */
export function StringListWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"stringList">>) {
  const items = stringsOf(value)
  const rows = useRowKeys(items.length)

  return (
    <div className="flex flex-col items-start gap-2" data-testid={testIdOf(path)}>
      {items.map((item, i) => (
        <div key={rows.keys[i]} className="flex w-full items-center gap-1">
          <Input
            className="font-regular"
            id={i === 0 ? inputId : undefined}
            aria-label={`${field.itemLabel} ${i + 1}`}
            value={item}
            onChange={(e) => onChange(items.map((x, j) => (j === i ? e.target.value : x)))}
          />
          <Button
            variant="ghost"
            size="icon-sm"
            className="text-text-tertiary hover:text-danger-text"
            aria-label={`Remove ${field.itemLabel} ${i + 1}`}
            onClick={() => {
              rows.removed(i)
              onChange(items.filter((_, j) => j !== i))
            }}
          >
            <XIcon aria-hidden="true" />
          </Button>
        </div>
      ))}
      <Button
        variant="ghost"
        size="sm"
        onClick={() => {
          rows.added()
          onChange([...items, ""])
        }}
      >
        + {field.itemLabel}
      </Button>
    </div>
  )
}

/** A CEL expression, revealed as a formula. */
export function CelWidget({ field, value, onChange, path, inputId }: WidgetProps<FieldOf<"cel">>) {
  const env = useEditorEnv()
  const literal = typeof value === "number" || typeof value === "boolean"
  const yamlPath = yamlPathOf(env.nodeId, path)

  return (
    <FormulaReveal
      storeKey={`${env.graphId}:${yamlPath}`}
      summary={textOf(value).trim() === "" ? "Not set yet" : "Set by a formula"}
      testId={testIdOf(path)}
    >
      <CelInput
        id={inputId}
        value={textOf(value)}
        onChange={(text) => onChange(celValue(text, value))}
        yamlPath={yamlPath}
        locals={field.locals ?? []}
        noCheck={literal}
        testId={testIdOf(path)}
        placeholder={field.placeholder || undefined}
      />
    </FormulaReveal>
  )
}

/**
 * A duration: a number and a unit, a parameter, or a formula, with a plain echo ("waits 1 hour
 * 30 minutes"). FETCH's deadline takes only a fixed time.
 */
export function DurationWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"duration">>) {
  const env = useEditorEnv()
  const info = useFieldInfo(path)
  const key = String(path[path.length - 1] ?? "")

  return (
    <DurationInput
      id={inputId}
      value={value}
      onChange={onChange}
      yamlPath={yamlPathOf(env.nodeId, path)}
      verb={durationVerb(key)}
      literalOnly={field.literalOnly}
      defaultText={typeof info.default === "string" ? info.default : undefined}
      testId={testIdOf(path)}
    />
  )
}

/** A whole number, or an expression that gives one. */
export function IntOrExprWidget({
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"intOrExpr">>) {
  const env = useEditorEnv()
  const text = textOf(value)
  const isExpression = typeof value === "string" && value !== ""
  const check = useLiveCheck(
    isExpression ? `${env.nodeId}\u0000${formatPath(path)}\u0000${text}` : null,
    () => env.checkExpression({ source: text, yamlPath: yamlPathOf(env.nodeId, path), locals: [] }),
  )

  return (
    <div className="flex flex-col gap-1.5">
      <Input
        className="font-mono text-sm font-regular"
        id={inputId}
        value={text}
        spellCheck={false}
        placeholder="a number, or an expression such as params.max_attempts"
        data-testid={testIdOf(path)}
        onChange={(e) => onChange(intOrExprValue(e.target.value, value))}
      />
      <CheckLine state={check} testId={`check-${testIdOf(path)}`} />
    </div>
  )
}
