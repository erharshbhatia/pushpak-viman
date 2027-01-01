/**
 * Small inputs the scenario forms share: a text box with suggestions (free text stays
 * possible), a select that keeps a value it does not list, a count box, a "one per line" list,
 * a typed value box, and a table of `key → value` rows for the map-shaped checks (`ctx`,
 * `visit_count`, `tool_calls`, `decisions`, `created`, event payloads). Lists edited by index
 * get stable row keys (`useRowKeys`), so a row's local state follows the row when rows above it
 * are removed or moved.
 */
import { XIcon } from "@phosphor-icons/react"
import { useId, useState, type ReactNode } from "react"

import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { cn } from "@/shared/lib/cn"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Field, FieldDescription, FieldLabel, FieldSet, FieldTitle } from "@/shared/ui/field"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import {
  kindOfValue,
  linesToList,
  listToLines,
  renameKey,
  scalarText,
  valueFromText,
} from "../../model/tests/forms"
import { kindOfType, VALUE_KINDS, type ValueKind } from "../../model/tests/positions"
import { TIME_CHOICES, type Choice } from "../../model/tests/words"

/** An empty list of names, shared by the defaults below so each is the same value every render. */
const NO_STRINGS: readonly string[] = []

const asChoices = (options: readonly (string | Choice)[]): Choice[] =>
  options.map((o) => (typeof o === "string" ? { value: o } : o))

/** A text box with a suggestion list. */
export function SuggestInput({
  value,
  onChange,
  options,
  ariaLabel,
  placeholder,
  mono = true,
  invalid,
  disabled,
  onBlur,
}: {
  value: string
  onChange: (text: string) => void
  options: readonly (string | Choice)[]
  ariaLabel: string
  placeholder?: string
  mono?: boolean
  invalid?: boolean
  disabled?: boolean
  onBlur?: () => void
}) {
  const listId = useId()

  return (
    <>
      <Input
        className={cn("font-regular", mono && "font-mono text-sm")}
        aria-label={ariaLabel}
        aria-invalid={invalid || undefined}
        list={options.length ? listId : undefined}
        placeholder={placeholder}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        onBlur={onBlur}
      />
      {options.length > 0 && (
        <datalist id={listId}>
          {asChoices(options).map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </datalist>
      )}
    </>
  )
}

/** A select; a stored value that is not offered stays selectable (marked), so nothing is lost. */
export function PickSelect({
  value,
  onChange,
  options,
  ariaLabel,
  empty,
  unknownLabel = "not offered here",
  className,
}: {
  value: string
  onChange: (value: string) => void
  options: readonly (string | Choice)[]
  ariaLabel: string
  /** Label of the empty choice; omitted: no empty choice unless the value is empty. */
  empty?: string
  unknownLabel?: string
  /** The select's frame (its width). */
  className?: string
}) {
  const choices = asChoices(options)
  const known = value === "" || choices.some((c) => c.value === value)

  return (
    <OptionSelect
      className={cn("w-full font-regular", className)}
      aria-label={ariaLabel}
      value={value}
      options={[
        ...(empty !== undefined || value === "" ? [{ value: "", label: empty ?? "—" }] : []),
        ...(known ? [] : [{ value, label: `${value} (${unknownLabel})` }]),
        ...choices.map((c) => ({ value: c.value, label: c.label ?? c.value })),
      ]}
      onValueChange={onChange}
    />
  )
}

/** A whole number of at least `min` (an emptied box falls back to `min`). */
export function CountInput({
  value,
  onChange,
  ariaLabel,
  min = 0,
}: {
  value: JsonValue | undefined
  onChange: (n: number) => void
  ariaLabel: string
  min?: number
}) {
  return (
    <Input
      className="w-20 font-regular tabular-nums"
      type="number"
      min={min}
      step={1}
      aria-label={ariaLabel}
      value={typeof value === "number" ? value : ""}
      onChange={(e) => {
        const n = Number(e.target.value)

        onChange(e.target.value !== "" && Number.isInteger(n) && n >= min ? n : min)
      }}
    />
  )
}

/** A list of phrases, one per line (commas inside a phrase are kept). */
export function LinesInput({
  value,
  onChange,
  ariaLabel,
  placeholder,
}: {
  value: JsonValue | undefined
  onChange: (items: string[]) => void
  ariaLabel: string
  placeholder?: string
}) {
  const [text, setText] = useState<string | null>(null)
  const shown = text ?? listToLines(value)

  return (
    <Textarea
      className="min-h-0 font-regular"
      aria-label={ariaLabel}
      placeholder={placeholder ?? "one phrase per line"}
      rows={Math.max(2, shown.split("\n").length)}
      value={shown}
      onChange={(e) => {
        setText(e.target.value)
        onChange(linesToList(e.target.value))
      }}
      onBlur={() => setText(null)}
    />
  )
}

const KIND_CHOICES: Choice[] = [
  { value: "text", label: "text" },
  { value: "number", label: "number" },
  { value: "bool", label: "yes / no" },
]

/**
 * A scalar typed as text, number or yes/no. The kind starts from the stored value, else from
 * `type` (a slot type: `int` → number, `bool` → yes/no); it can be changed. While the box has
 * focus the typed text is kept as typed (`7400.`, `-`), and stored converted.
 */
export function TypedValueInput({
  label,
  value,
  onChange,
  type,
  suggestions = NO_STRINGS,
}: {
  label: string
  value: JsonValue
  onChange: (v: JsonValue) => void
  type?: string
  suggestions?: readonly string[]
}) {
  const [chosen, setChosen] = useState<ValueKind | null>(null)
  const [draft, setDraft] = useState<string | null>(null)
  const stored = value === "" ? null : kindOfValue(value)
  const kind: ValueKind = chosen ?? stored ?? kindOfType(type)
  const shown = draft ?? scalarText(value)

  return (
    <span className="flex items-center gap-2">
      <PickSelect
        className="w-32 shrink-0"
        ariaLabel={`${label} kind`}
        value={kind}
        options={KIND_CHOICES}
        onChange={(k) => {
          // Only the three kinds are offered, and the shown kind is always one of them.
          if (!isOneOf(VALUE_KINDS, k)) return

          setChosen(k)
          onChange(valueFromText(k === "bool" ? "true" : shown, k))
        }}
      />
      {kind === "bool" ? (
        <PickSelect
          ariaLabel={`${label} value`}
          value={value === true ? "true" : "false"}
          options={[
            { value: "true", label: "yes (true)" },
            { value: "false", label: "no (false)" },
          ]}
          onChange={(v) => onChange(v === "true")}
        />
      ) : (
        <SuggestInput
          ariaLabel={`${label} value`}
          value={shown}
          options={suggestions}
          mono={kind === "number"}
          invalid={kind === "number" && typeof value !== "number" && shown !== ""}
          placeholder={type ? `a ${type}` : "value"}
          onChange={(v) => {
            setChosen(kind)
            setDraft(v)
            onChange(valueFromText(v, kind))
          }}
          onBlur={() => setDraft(null)}
        />
      )}
    </span>
  )
}

/** A row's name: kept as typed while it clashes (shown as an error), renamed when it does not. */
function KeyInput({
  name,
  label,
  options,
  rename,
}: {
  name: string
  label: string
  options: readonly (string | Choice)[]
  /** Renames the row; false when `next` is not allowed (taken, reserved, empty). */
  rename: (next: string) => boolean
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const clash = draft !== null && draft !== name

  return (
    <SuggestInput
      ariaLabel={label}
      value={draft ?? name}
      options={options}
      invalid={clash}
      onChange={(next) => setDraft(rename(next) ? null : next)}
      onBlur={() => setDraft(null)}
    />
  )
}

/** One row's value as a key/value editor draws it: the value, how to change it, its key. */
export interface ValueRow {
  value: JsonValue
  set: (v: JsonValue) => void
  key: string
}

/**
 * `key → value` rows. Each row: the key (with suggestions), the value (`renderValue`), remove.
 * "Add" appends the first unused suggestion (or an empty name) with `emptyValue`. Names in
 * `reserved` (and empty names, and names already used) are refused.
 */
export function MapRows({
  value,
  onChange,
  keyLabel,
  keyOptions,
  renderValue,
  emptyValue,
  addLabel,
  testId,
  reserved = NO_STRINGS,
  pickKeys = false,
}: {
  value: JsonValue | undefined
  onChange: (next: JsonObject | undefined) => void
  keyLabel: string
  keyOptions: readonly (string | Choice)[]
  renderValue: (row: ValueRow) => ReactNode
  emptyValue: JsonValue
  addLabel: string
  testId?: string
  reserved?: readonly string[]
  /** Keys are picked from `keyOptions` by their labels, never typed. */
  pickKeys?: boolean
}) {
  const object: JsonObject =
    value !== null && typeof value === "object" && !Array.isArray(value) ? value : {}
  const entries = Object.entries(object)
  const rows = useRowKeys(entries.length)
  const emit = (next: JsonObject) => onChange(Object.keys(next).length ? next : undefined)
  const unused = asChoices(keyOptions).find((o) => !Object.hasOwn(object, o.value))?.value ?? ""

  return (
    <div className="flex flex-col items-start gap-2" data-testid={testId}>
      {entries.map(([key, v], i) => (
        <div
          className="flex flex-wrap items-center gap-2 [&>[data-slot=input]]:w-60 [&>[data-slot=select-trigger]]:w-60"
          key={rows.keys[i]}
        >
          {pickKeys ? (
            <PickSelect
              ariaLabel={`${keyLabel} ${i + 1}`}
              value={key}
              options={asChoices(keyOptions).filter(
                (o) => o.value === key || !Object.hasOwn(object, o.value),
              )}
              onChange={(next) => {
                const renamed = renameKey({ object, key, next })

                if (renamed) emit(renamed)
              }}
            />
          ) : (
            <KeyInput
              name={key}
              label={`${keyLabel} ${i + 1}`}
              options={keyOptions}
              rename={(next) => {
                if (next.trim() === "" || reserved.includes(next)) return false

                const renamed = renameKey({ object, key, next })

                if (renamed) emit(renamed)

                return renamed !== null
              }}
            />
          )}
          {renderValue({ value: v, set: (nv) => emit({ ...object, [key]: nv }), key })}
          <RemoveRow
            label={`Remove ${keyLabel} ${i + 1}`}
            onClick={() => {
              rows.removed(i)
              emit(Object.fromEntries(entries.filter(([k]) => k !== key)))
            }}
          />
        </div>
      ))}
      <Button
        variant="ghost"
        size="sm"
        disabled={Object.hasOwn(object, unused)}
        onClick={() => {
          rows.added()
          emit({ ...object, [unused]: emptyValue })
        }}
      >
        {addLabel}
      </Button>
    </div>
  )
}

/** An ordered list of names (each with suggestions), for `assert.visited`. */
export function ListRows({
  value,
  onChange,
  itemLabel,
  options,
  addLabel,
}: {
  value: JsonValue | undefined
  onChange: (next: string[] | undefined) => void
  itemLabel: string
  options: readonly (string | Choice)[]
  addLabel: string
}) {
  const items = Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []
  const rows = useRowKeys(items.length)
  const emit = (next: string[]) => onChange(next.length ? next : undefined)

  return (
    <div className="flex flex-col items-start gap-2">
      {items.map((item, i) => (
        <div className="flex items-center gap-2 [&>[data-slot=input]]:w-60" key={rows.keys[i]}>
          <span className="w-5 text-xs leading-xs text-text-tertiary tabular-nums">{i + 1}.</span>
          <SuggestInput
            ariaLabel={`${itemLabel} ${i + 1}`}
            value={item}
            options={options}
            onChange={(next) => emit(items.map((x, j) => (j === i ? next : x)))}
          />
          <RemoveRow
            label={`Remove ${itemLabel} ${i + 1}`}
            onClick={() => {
              rows.removed(i)
              emit(items.filter((_, j) => j !== i))
            }}
          />
        </div>
      ))}
      <Button
        variant="ghost"
        size="sm"
        onClick={() => {
          rows.added()
          emit([...items, ""])
        }}
      >
        {addLabel}
      </Button>
    </div>
  )
}

/** A labelled block for a control that is not a single input (no wrapping `<label>`). */
export function Group({
  label,
  help,
  children,
}: {
  label: string
  help?: ReactNode
  children: ReactNode
}) {
  return (
    // A fieldset laid out as a vertical Field (`group/field`, gap-1.5), with the fieldset's own
    // border, padding, margin and min-width cleared.
    <FieldSet
      aria-label={label}
      className="group/field m-0 w-full min-w-0 gap-1.5 border-0 p-0 *:w-auto"
    >
      <FieldTitle>{label}</FieldTitle>
      {children}
      {help ? <FieldDescription>{help}</FieldDescription> : null}
    </FieldSet>
  )
}

const OTHER_TIME = "__other__"

/** A time to let pass: a list of common times, and "Other…" for a typed one (`90m`, `3d`). */
export function TimeInput({
  value,
  onChange,
  ariaLabel,
}: {
  value: string
  onChange: (text: string) => void
  ariaLabel: string
}) {
  const listed = TIME_CHOICES.some((c) => c.value === value)
  const [other, setOther] = useState(!listed && value !== "")

  return (
    <span className="flex items-center gap-2">
      <PickSelect
        className="w-48"
        ariaLabel={ariaLabel}
        value={other ? OTHER_TIME : value}
        options={[...TIME_CHOICES, { value: OTHER_TIME, label: "Other…" }]}
        onChange={(v) => {
          if (v === OTHER_TIME) {
            setOther(true)

            return
          }

          setOther(false)
          onChange(v)
        }}
      />
      {other && (
        <Input
          className="w-48 font-regular"
          aria-label={`${ariaLabel} (other)`}
          placeholder="e.g. 90m, 3h or 2d"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </span>
  )
}

/** A labelled control in a test's forms: the label, the control, then the line under it. */
export function FormField({
  label,
  help,
  children,
}: {
  label: ReactNode
  help?: ReactNode
  children: ReactNode
}) {
  return (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      {children}
      {help ? <FieldDescription>{help}</FieldDescription> : null}
    </Field>
  )
}

/** The × that removes a row (a script entry, a saved value, a visited card). */
export function RemoveRow({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      className="shrink-0 text-text-tertiary hover:text-danger-text"
      aria-label={label}
      title={label}
      onClick={onClick}
    >
      <XIcon aria-hidden="true" />
    </Button>
  )
}
