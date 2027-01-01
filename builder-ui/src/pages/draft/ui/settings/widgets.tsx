/** Small form pieces the settings panels share: labelled fields, lists, key renames, typed fields. */
import { XIcon } from "@phosphor-icons/react"
import { useId, useState, type ReactNode } from "react"

import {
  freshKey,
  numberFromText,
  removeEntry,
  renameEntry,
  splitList,
  stringList,
  Diagnostics,
} from "@/entities/flow"
import type { HelpRef } from "@/features/help"
import { HelpLink } from "@/features/help"
import { PRIMITIVE_TYPES } from "@/pages/draft/model/types/type-expr"
import { TypeBuilder } from "@/pages/draft/ui/types/TypeBuilder"
import type { FieldCheck } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"
import { languageLabel, languagesToAdd } from "@/shared/lib/languages"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import { keyFromText } from "../../model/settings/key-name"
import type { FieldHelp } from "../../model/settings/schema-help"

/**
 * A labelled field. `group` is for a field holding several controls (a table, a list of rows):
 * a `<label>` passes every click on its text to its first control, so "Inputs" would press the
 * table's "Add field" button. A group is a `<div role="group">` named by its label.
 */
export function Field({
  label,
  help,
  children,
  testId,
  helpRef,
  group,
}: {
  label: string
  help?: FieldHelp | string
  children: ReactNode
  testId?: string
  /** The guide entry its "?" opens. */
  helpRef?: HelpRef
  /** Several controls: a named group, not a `<label>`. */
  group?: boolean
}) {
  const info = typeof help === "string" ? { description: help, required: false } : help
  const labelId = useId()
  const Wrapper = group ? "div" : "label"

  return (
    <Wrapper
      className="settings-field m-0 flex min-w-0 flex-col gap-1.5"
      data-testid={testId}
      role={group ? "group" : undefined}
      aria-labelledby={group ? labelId : undefined}
    >
      <span
        className="settings-label flex items-center gap-1.5 text-sm leading-xs font-medium text-text"
        id={labelId}
      >
        {label}
        {info?.required ? <span className="font-regular text-danger"> *</span> : null}
        {helpRef ? (
          <>
            {" "}
            <HelpLink to={helpRef} label={label} />
          </>
        ) : null}
      </span>
      {children}
      {/* A schema pattern (a regex) is never shown: authors get plain words. */}
      {info?.description ? (
        <span className="settings-help m-0 text-xs leading-xs text-text-secondary">
          {info.description}
        </span>
      ) : null}
    </Wrapper>
  )
}

/** A text input that reports every change; `multiline` makes it a three-row text area. */
export function TextInput({
  value,
  onChange,
  placeholder,
  ariaLabel,
  multiline,
  mono,
}: {
  value: string
  onChange: (text: string) => void
  placeholder?: string
  ariaLabel?: string
  multiline?: boolean
  mono?: boolean
}) {
  const className = cn("font-regular", mono && "font-mono text-sm")

  return multiline ? (
    <Textarea
      className={cn("min-h-0", className)}
      value={value}
      placeholder={placeholder}
      aria-label={ariaLabel}
      rows={3}
      onChange={(e) => onChange(e.target.value)}
    />
  ) : (
    <Input
      className={className}
      value={value}
      placeholder={placeholder}
      aria-label={ariaLabel}
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

/**
 * A number field that only ever reports numbers: text that is not a number yet (empty, `-`) is
 * kept on screen until it is one, or put back to the stored value on blur.
 */
export function NumberInput({
  value,
  onChange,
  ariaLabel,
}: {
  value: number
  onChange: (value: number) => void
  ariaLabel?: string
}) {
  const [text, setText] = useState<string | null>(null)

  return (
    <Input
      className="w-28 font-mono text-sm font-regular"
      type="number"
      aria-label={ariaLabel}
      value={text ?? String(value)}
      onChange={(e) => {
        setText(e.target.value)
        const n = numberFromText(e.target.value)

        if (n !== null) onChange(n)
      }}
      onBlur={() => setText(null)}
    />
  )
}

/** A dropdown of `options` that keeps showing a stored value it does not list. */
export function Select({
  value,
  options,
  onChange,
  ariaLabel,
  allowEmpty,
  labels,
}: {
  value: string
  options: readonly string[]
  onChange: (value: string) => void
  ariaLabel?: string
  allowEmpty?: boolean
  /** Plain names shown for option values (the value is what is stored). */
  labels?: Readonly<Record<string, string>>
}) {
  const known = options.includes(value) || value === ""

  return (
    <OptionSelect
      className="w-full font-regular"
      value={value}
      aria-label={ariaLabel}
      options={[
        ...(allowEmpty || value === "" ? [{ value: "", label: "—" }] : []),
        ...(known ? [] : [{ value, label: value }]),
        ...options.map((o) => ({ value: o, label: labels?.[o] ?? o })),
      ]}
      onValueChange={onChange}
    />
  )
}

/** A list of strings edited as comma/newline separated text (kept as typed until blur). */
export function StringListInput({
  value,
  onChange,
  ariaLabel,
  placeholder,
}: {
  value: JsonValue | undefined
  onChange: (items: string[]) => void
  ariaLabel?: string
  placeholder?: string
}) {
  const items = stringList(value)
  const [text, setText] = useState<string | null>(null)

  return (
    <Input
      className="font-regular"
      aria-label={ariaLabel}
      placeholder={placeholder ?? "comma separated"}
      value={text ?? items.join(", ")}
      onChange={(e) => {
        setText(e.target.value)
        onChange(splitList(e.target.value))
      }}
      onBlur={() => setText(null)}
    />
  )
}

/** The name of a map entry, renamed on blur (a clash is refused and shown). */
export function KeyName({
  name,
  map,
  onRename,
  ariaLabel,
}: {
  name: string
  map: JsonObject
  onRename: (next: JsonObject, newName: string) => void
  ariaLabel?: string
}) {
  const [text, setText] = useState(name)
  const [clash, setClash] = useState(false)
  const commit = () => {
    const key = keyFromText(text)
    const next = renameEntry({ map, from: name, to: key })

    if (next === null) {
      setClash(key !== name && key !== "")

      if (key === "") setText(name)

      return
    }

    setClash(false)
    setText(key)

    if (key !== name) onRename(next, key)
  }

  return (
    <Input
      className="font-mono text-sm font-regular"
      aria-invalid={clash || undefined}
      aria-label={ariaLabel ?? "name"}
      title={clash ? "That name is already used" : undefined}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit()
      }}
    />
  )
}

/** Add-entry button for a map: a fresh key with `initial` as its value. */
export function AddEntry({
  map,
  base,
  initial,
  onChange,
  label,
}: {
  map: JsonObject
  base: string
  initial: JsonValue
  onChange: (next: JsonObject) => void
  label: string
}) {
  return (
    <Button
      variant="outline"
      size="sm"
      className="w-fit"
      onClick={() => onChange({ ...map, [freshKey(map, base)]: initial })}
    >
      {label}
    </Button>
  )
}

/**
 * "Add a language": a list of languages by name that stores the proper code (`hi`, `bn`), so a
 * free-text key like `Hindi` or `en_2` can never be added.
 * Every place that adds a language uses this one picker.
 */
export function LanguagePicker({
  present,
  onAdd,
  label = "Add a language",
  testId,
}: {
  /** Language codes already used (not offered again). */
  present: Iterable<string>
  onAdd: (code: string) => void
  label?: string
  testId?: string
}) {
  const options = languagesToAdd(present)

  if (options.length === 0) return null

  return (
    <OptionSelect
      className="font-regular"
      aria-label={label}
      data-testid={testId}
      value=""
      options={[
        { value: "", label: `${label}…` },
        ...options.map((l) => ({ value: l.code, label: languageLabel(l.code) })),
      ]}
      onValueChange={(code) => {
        if (code) onAdd(code)
      }}
    />
  )
}

/** A language key as its name (an unknown key is shown as typed, marked). */
export function LanguageName({ code }: { code: string }) {
  const label = languageLabel(code)

  return label === code ? (
    <span
      className="settings-language unknown text-warning-text"
      title="Not a language code"
      data-testid="language-unknown"
    >
      {code} (not a language)
    </span>
  ) : (
    <span className="settings-language" title={code}>
      {label}
    </span>
  )
}

/** A small icon button that removes one entry. */
export function RemoveButton({
  onClick,
  label = "Remove",
}: {
  onClick: () => void
  label?: string
}) {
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

/** A field of a `FieldSpecTable` renamed or removed (policies make their rules follow it). */
export type FieldChange =
  | { kind: "rename"; from: string; to: string }
  | { kind: "remove"; name: string }

/** `dict[str, FieldSpec]` (`{type, required}`): interface inputs/outputs, local type fields, policy output. */
export function FieldSpecTable({
  value,
  onChange,
  typeOptions,
  testId,
}: {
  value: JsonValue | undefined
  /** The new fields; `change` says which field was renamed or removed, if one was. */
  onChange: (next: JsonObject, change?: FieldChange) => void
  typeOptions: readonly string[]
  testId?: string
}) {
  const fields = asObject(value)

  return (
    <div className="flex flex-col items-start gap-2" data-testid={testId}>
      <table className="w-full border-separate border-spacing-0 overflow-hidden rounded-md border border-border text-left text-sm leading-sm">
        <thead className="bg-subtle text-xs leading-xs font-semibold tracking-[0.04em] text-text-tertiary uppercase">
          <tr>
            <th className="px-3 py-2 font-semibold">Field</th>
            <th className="px-3 py-2 font-semibold">Type</th>
            <th className="px-3 py-2 font-semibold">Required</th>
            <th className="w-10 px-3 py-2" />
          </tr>
        </thead>
        <tbody>
          {Object.entries(fields).map(([name, spec]) => {
            const field = asObject(spec)

            return (
              <tr
                key={name}
                className="[&>td]:border-t [&>td]:border-border [&>td]:px-3 [&>td]:py-1.5"
              >
                <td>
                  <KeyName
                    name={name}
                    map={fields}
                    onRename={(next, to) => onChange(next, { kind: "rename", from: name, to })}
                    ariaLabel="field name"
                  />
                </td>
                <td>
                  <TypeInput
                    value={typeof field.type === "string" ? field.type : ""}
                    options={typeOptions}
                    onChange={(type) => onChange({ ...fields, [name]: { ...field, type } })}
                  />
                </td>
                <td>
                  <Checkbox
                    aria-label={`${name} required`}
                    checked={field.required !== false}
                    onCheckedChange={(checked) =>
                      onChange({ ...fields, [name]: { ...field, required: checked } })
                    }
                  />
                </td>
                <td>
                  <RemoveButton
                    label={`Remove field ${name}`}
                    onClick={() => onChange(removeEntry(fields, name), { kind: "remove", name })}
                  />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <AddEntry
        map={fields}
        base="field"
        initial={{ type: "string", required: true }}
        onChange={onChange}
        label="Add field"
      />
    </div>
  )
}

const PRIMITIVES = new Set<string>(PRIMITIVE_TYPES)

/**
 * A type expression (`int`, `list<ns.Type>`, `enum[A, B]`): the type builder over the
 * suggested named types; it writes the same syntax and falls back to text for `map<…>`.
 */
export function TypeInput({
  value,
  options,
  onChange,
}: {
  value: string
  options: readonly string[]
  onChange: (value: string) => void
}) {
  const named = options.filter((o) => !PRIMITIVES.has(o))

  return <TypeBuilder value={value} namedTypes={named} onChange={onChange} />
}

/** The verdict of a live check: ok, the diagnostics, or that it is running. */
export function CheckVerdict({
  check,
  pending,
  testId,
}: {
  check: FieldCheck | undefined
  pending: boolean
  testId?: string
}) {
  if (pending && !check)
    return <span className="text-xs leading-xs text-text-tertiary">checking…</span>

  if (!check) return null

  if (check.valid && check.diagnostics.length === 0)
    return (
      <span className="text-xs leading-xs text-success-text" data-testid={testId}>
        ✓ valid
      </span>
    )

  return (
    <div data-testid={testId} data-valid={check.valid}>
      <Diagnostics items={check.diagnostics} />
    </div>
  )
}

/** One settings panel: a titled section with its help line. */
export function Panel({
  title,
  help,
  children,
  helpRef,
}: {
  title: string
  help?: string
  children: ReactNode
  /** The guide topic its "?" opens. */
  helpRef?: HelpRef
}) {
  return (
    <section
      className="settings-panel m-0 flex flex-col gap-3.5 rounded-lg border border-border bg-surface px-5 pt-4.5 pb-5"
      aria-label={title}
    >
      <h2 className="m-0 flex items-center gap-2 text-[15px] leading-5 font-semibold text-text">
        {title}
        {helpRef ? (
          <>
            {" "}
            <HelpLink to={helpRef} label={`${title} section`} testId="help-panel" />
          </>
        ) : null}
      </h2>
      {help ? (
        <p className="settings-help m-0 text-xs leading-xs text-text-secondary">{help}</p>
      ) : null}
      {children}
    </section>
  )
}
