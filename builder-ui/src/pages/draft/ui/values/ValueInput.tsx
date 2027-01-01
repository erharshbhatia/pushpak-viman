/**
 * `<ValueInput>`: every place a node expects a CEL *value*. The author picks
 * how to give it: Text (quoted and escaped for them), Text with fields (`Hi {{ctx.name}}`),
 * Number, Yes/No, From a saved field (a picker filtered to the expected type), Parameter, List
 * of texts, Helper (lists, numbers, if/then/else), Nothing (`UNKNOWN`), or Formula (the CEL
 * input, with a Presets menu).
 * Opening a stored value picks its mode by reading it (`detectValue`); nothing is rewritten
 * until the author edits.
 */
import { useCallback, useRef, useState } from "react"

import { chipLabel, specParams, valueLabelsOf, type TemplatePart } from "@/entities/flow"
import { isOneOf } from "@/shared/lib/guards"
import { canonical, type JsonValue } from "@/shared/lib/json"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import { useEditorEnv } from "../../model/editors/env"
import * as look from "../../model/editors/look"
import { scopeVocabulary } from "../../model/editors/scope"
import { rowsFor } from "../../model/values/rows"
import { fieldOf } from "../../model/values/template"
import {
  defaultModeFor,
  detectValue,
  encodeValue,
  enumValues,
  ADVANCED_MODES,
  MODE_LABELS,
  modesFor,
  switchText,
  VALUE_MODES,
  type ValueMode,
} from "../../model/values/value-mode"
import { DetailText, type DetailTextHandle } from "../details/DetailText"
import { useLiveCheck } from "../editors/env"
import { CelInput, CheckLine } from "../editors/widgets/CelInput"
import { FieldPicker, useScope, useTypeOf } from "./FieldPicker"
import { FormulaReveal } from "./FormulaReveal"
import { HelperEditor } from "./HelperEditor"
import { PresetsMenu } from "./PresetsMenu"

import "./values.css"

/**
 * The way of giving a value an author picked for a field that is still empty, by where it
 * sits: an empty value is not stored, so without this the field would
 * fall back to its default way when the panel opens again.
 */
const emptyModes = new Map<string, ValueMode>()

/** No node-local names: the default of `locals`, one array for every render. */
const NO_LOCALS: readonly string[] = []

/** `list`, plus `current` at the end when it is set and not one of them (a stored value kept). */
function withCurrent(list: readonly string[], current: string): string[] {
  const out = [...list]

  if (current && !list.includes(current)) out.push(current)

  return out
}

function isEmpty(value: JsonValue | undefined): boolean {
  return value === undefined || value === null || value === ""
}

export interface ValueInputProps {
  id: string
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
  /** Where the value sits (`nodes.<id>.set.ctx.x`): live checks report against it. */
  yamlPath: string
  locals?: readonly string[]
  /** The type the value should have (a tool input's, an interface output's), when known. */
  expectedType?: string | null | undefined
  modes?: readonly ValueMode[]
  /** The way an empty value starts in when no type is expected (else from the type). */
  startMode?: ValueMode
  testId?: string
  ariaLabel?: string
}

/** A CEL value field: a "how to give it" dropdown and the input of the picked way. */
export function ValueInput({
  id,
  value,
  onChange,
  yamlPath,
  locals = NO_LOCALS,
  expectedType,
  modes = VALUE_MODES,
  startMode,
  testId,
  ariaLabel,
}: ValueInputProps) {
  const env = useEditorEnv()
  const remembered = isEmpty(value) ? emptyModes.get(`${env.graphId}\u0000${yamlPath}`) : undefined
  const detected = detectValue(
    value,
    remembered ?? (expectedType ? defaultModeFor(expectedType) : (startMode ?? "formula")),
  )
  // The mode the author picked, with the value it was picked for: when the value changes from
  // outside (another node, an undo), the stored value decides again.
  const [chosen, setChosen] = useState<{ mode: ValueMode; text: string; for: string } | null>(null)
  const valueKey = canonical(value ?? null)
  const active = chosen && chosen.for === valueKey ? chosen : null
  const mode = active?.mode ?? detected.mode
  const text = active?.text ?? detected.text

  const templateBox = useRef<DetailTextHandle>(null)
  const typeOf = useTypeOf(locals)
  const scope = useScope(locals)

  const source = typeof value === "string" ? value : ""
  const checkKey =
    (mode === "field" || mode === "param") && source.trim() !== ""
      ? `${yamlPath}\u0000${locals.join(",")}\u0000${source}`
      : null
  const check = useLiveCheck(checkKey, () => env.checkExpression({ source, yamlPath, locals }))
  const params = Object.keys(specParams(env.spec))
  const options = enumValues(expectedType)
  // The catalog's words for an enum's values ("GPU error" for `GPU_ERROR`).
  const optionLabels = options ? valueLabelsOf(expectedType, scopeVocabulary(env.catalog)) : null
  const fitting = modesFor(expectedType)
  const allowed = modes.filter((m) => fitting.includes(m))
  const offered = allowed.length > 0 ? allowed : modes
  const shownModes = offered.includes(mode) ? offered : [...offered, mode]
  // Formula, parameter, helper and "nothing" are rarely needed: kept under "Advanced".
  const everyday = shownModes.filter((m) => !ADVANCED_MODES.includes(m))
  const advanced = shownModes.filter((m) => ADVANCED_MODES.includes(m))

  /** A saved value in the text, by its name in the list ("Ticket › Ticket ID"), never its path. */
  const fieldWords = useCallback(
    (part: TemplatePart) => {
      const path = part.kind === "text" ? null : fieldOf(part.source)
      const named = path === null ? null : scope.find((f) => f.path === path)?.label

      return named ?? chipLabel({ part, spec: env.spec, types: env.catalog.types })
    },
    [scope, env.spec, env.catalog.types],
  )

  const write = (nextMode: ValueMode, nextText: string) => {
    const next = encodeValue({ mode: nextMode, text: nextText, previous: value, typeOf })

    setChosen({ mode: nextMode, text: nextText, for: canonical(next ?? null) })
    onChange(next)
  }
  const pick = (nextMode: ValueMode) => {
    // "Nothing" has no blank to fill: picking it is the edit.
    if (nextMode === "unknown") {
      write("unknown", "")

      return
    }

    if (isEmpty(value)) emptyModes.set(`${env.graphId}\u0000${yamlPath}`, nextMode)

    setChosen({
      mode: nextMode,
      text: switchText({ state: { mode, text }, stored: value, to: nextMode }),
      for: valueKey,
    })
  }

  return (
    <div className="value-input" data-mode={mode}>
      <div className="value-row">
        <OptionSelect
          className="w-[150px] shrink-0 font-regular"
          aria-label={`${ariaLabel ?? "value"}: how to give it`}
          value={mode}
          data-testid={testId ? `${testId}-mode` : undefined}
          options={[
            ...everyday.map((m) => ({ value: m, label: MODE_LABELS[m] })),
            ...(advanced.length > 0
              ? [
                  {
                    group: "Advanced",
                    options: advanced.map((m) => ({ value: m, label: MODE_LABELS[m] })),
                  },
                ]
              : []),
          ]}
          onValueChange={(next) => {
            if (isOneOf(VALUE_MODES, next)) pick(next)
          }}
        />
        <div className="value-editor">
          {mode === "text" &&
            (options ? (
              <OptionSelect
                className="w-full font-regular"
                id={id}
                aria-label={ariaLabel}
                value={text}
                data-testid={testId}
                options={[
                  { value: "", label: "—" },
                  ...withCurrent(options, text).map((o) => ({
                    value: o,
                    label: optionLabels?.[o] ?? o,
                  })),
                ]}
                onValueChange={(next) => write("text", next)}
              />
            ) : (
              <Textarea
                className="min-h-0 resize-y font-regular"
                id={id}
                aria-label={ariaLabel}
                rows={rowsFor(text)}
                value={text}
                placeholder="type the text (no quotes needed)"
                data-testid={testId}
                onChange={(e) => write("text", e.target.value)}
              />
            ))}
          {mode === "template" && (
            <div className="value-template">
              <DetailText
                ref={templateBox}
                value={text}
                label={fieldWords}
                ariaLabel={ariaLabel ?? "Text with fields"}
                placeholder="e.g. Customer reported: then add a field"
                testId={testId}
                onChange={(next) => write("template", next)}
              />
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs leading-xs text-text-tertiary">
                <span>
                  Type the words, then add a saved value where it goes; a missing value shows as
                  “unknown”.
                </span>
                <OptionSelect
                  className="w-full font-regular"
                  aria-label="insert a field"
                  value=""
                  data-testid={testId ? `${testId}-insert` : undefined}
                  options={[
                    { value: "", label: "+ insert a field" },
                    ...scope.flatMap((f) =>
                      f.path.includes(".") ? [{ value: f.path, label: f.label ?? f.path }] : [],
                    ),
                  ]}
                  onValueChange={(path) => {
                    if (path) templateBox.current?.insert(`{{${path}}}`)
                  }}
                />
              </div>
            </div>
          )}
          {mode === "list" && (
            <Textarea
              className="min-h-0 resize-y font-regular"
              id={id}
              aria-label={ariaLabel}
              rows={Math.max(2, rowsFor(text))}
              value={text}
              placeholder="one item per line"
              data-testid={testId}
              onChange={(e) => write("list", e.target.value)}
            />
          )}
          {mode === "unknown" && (
            <span className="text-text-tertiary" data-testid={testId}>
              Clears the value: it reads as unknown (missing) from here on.
            </span>
          )}
          {mode === "helper" && (
            <HelperEditor
              id={id}
              source={typeof value === "string" ? value : ""}
              onSource={(next) => write("helper", next)}
              yamlPath={yamlPath}
              locals={locals}
              testId={testId ?? id}
            />
          )}
          {mode === "number" && (
            <Input
              className="font-regular"
              id={id}
              type="number"
              step="any"
              aria-label={ariaLabel}
              value={text}
              data-testid={testId}
              onChange={(e) => write("number", e.target.value)}
            />
          )}
          {mode === "bool" && (
            <OptionSelect
              className="w-full font-regular"
              id={id}
              aria-label={ariaLabel}
              value={text === "false" ? "false" : "true"}
              data-testid={testId}
              options={[
                { value: "true", label: "Yes" },
                { value: "false", label: "No" },
              ]}
              onValueChange={(next) => write("bool", next)}
            />
          )}
          {mode === "field" && (
            <FieldPicker
              id={id}
              value={text}
              expectedType={expectedType}
              locals={locals}
              testId={testId}
              ariaLabel={ariaLabel}
              onChange={(path) => write("field", path)}
            />
          )}
          {mode === "param" && (
            <OptionSelect
              className="w-full font-regular"
              id={id}
              aria-label={ariaLabel}
              value={text}
              data-testid={testId}
              options={[
                { value: "", label: "— parameter —" },
                ...withCurrent(params, text).map((p) => ({ value: p, label: p })),
              ]}
              onValueChange={(next) => write("param", next)}
            />
          )}
          {mode === "formula" && (
            <div className="value-formula">
              <FormulaReveal
                storeKey={`${env.graphId}:${yamlPath}`}
                summary={text.trim() === "" ? "Not set yet" : "Set by a formula"}
                testId={testId ?? id}
              >
                <CelInput
                  id={id}
                  value={text}
                  onChange={(next) => write("formula", next)}
                  yamlPath={yamlPath}
                  locals={locals}
                  noCheck={typeof value === "number" || typeof value === "boolean"}
                  placeholder="a formula, e.g. size(ctx.accounts) == 1"
                  testId={testId}
                />
                <PresetsMenu
                  id={id}
                  locals={locals}
                  testId={testId ? `${testId}-presets` : undefined}
                  onInsert={(built) => write("formula", built)}
                />
              </FormulaReveal>
            </div>
          )}
        </div>
      </div>
      {(mode === "field" || mode === "param") && (
        <CheckLine state={check} testId={testId ? `check-${testId}` : undefined} source={source} />
      )}
      {mode === "param" && params.length === 0 && (
        <div className={look.note.warning}>
          no parameters yet (add one under Settings → Parameters)
        </div>
      )}
    </div>
  )
}
