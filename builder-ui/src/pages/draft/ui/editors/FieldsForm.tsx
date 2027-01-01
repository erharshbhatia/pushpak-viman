/**
 * Renders a list of `FieldDef`s over one JSON object (a node config, or a nested object such
 * as a FETCH call): a labelled row per field, the widget for its kind (looked up in `WIDGETS`,
 * one entry per kind), its schema metadata and its validation diagnostics. Composite widgets
 * (maps, nested objects, lists of objects) live here because they render nested forms.
 */
import { ArrowDownIcon, ArrowUpIcon, XIcon } from "@phosphor-icons/react"
import type { ComponentType, ReactElement } from "react"

import {
  documentRefs,
  freeKey,
  textOf,
  getAt,
  renameKey,
  setAt,
  yamlPathOf,
  type JsonPath,
  PlainDiagnostic,
  specContext,
} from "@/entities/flow"
import { HelpLink, helpRef } from "@/features/help"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { cn } from "@/shared/lib/cn"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"

import { plainHelp } from "../../model/catalog/plain"
import { useEditorEnv } from "../../model/editors/env"
import { findingWordsFor } from "../../model/editors/finding-words"
import { slotOfPath } from "../../model/editors/inline/model"
import * as look from "../../model/editors/look"
import type {
  FieldDef,
  FieldKind,
  FieldOf,
  KeySuggestion,
  WidgetProps,
} from "../../model/editors/types"
import { refOptions } from "../../model/editors/widgets/ref-options"
import { diagnosticsUnder, formatPath } from "../../model/graph/session"
import { FormulaReveal } from "../values/FormulaReveal"

import "../values/values.css"
import { ValueInput } from "../values/ValueInput"
import { InputRows } from "./autofill/InputRows"
import { RememberRows } from "./autofill/RememberRows"
import {
  EventSourceWidget,
  HintListWidget,
  OutcomeWidget,
  SubgraphWidget,
  ToolListWidget,
  ToolWidget,
} from "./widgets/catalog"
import { CtxPathWidget, RefWidget, TypeRefWidget } from "./widgets/refs"
import {
  BooleanWidget,
  Combo,
  CelWidget,
  DurationWidget,
  EnumListWidget,
  EnumWidget,
  IntOrExprWidget,
  LongTextWidget,
  NumberWidget,
  StringListWidget,
  TextWidget,
  useFieldInfo,
} from "./widgets/simple"
import {
  BudgetWidget,
  ConfidenceWidget,
  IdempotencyKeyWidget,
  ReasonCodesWidget,
  ValueWidget,
} from "./widgets/values"

/** The fields to draw, the object they edit and where that object sits in the node. */
export interface FieldsFormProps {
  fields: readonly FieldDef[]
  /** The object the field paths are relative to. */
  scope: JsonObject
  onChange: (scope: JsonObject) => void
  /** Where `scope` sits inside the node config (`[]` for the config itself). */
  base: JsonPath
}

/** A labelled row per field, each with the widget for its kind and its findings. */
export function FieldsForm({ fields, scope, onChange, base }: FieldsFormProps) {
  return (
    <div className="fields flex flex-col gap-4.5">
      {fields.flatMap((field) =>
        !field.visible || field.visible(scope)
          ? [
              <FieldRow
                key={formatPath(field.path)}
                field={field}
                scope={scope}
                base={base}
                onChange={(value) => onChange(setAt({ root: scope, path: field.path, value }))}
              />,
            ]
          : [],
      )}
    </div>
  )
}

function FieldRow({
  field,
  scope,
  base,
  onChange,
}: {
  field: FieldDef
  scope: JsonObject
  base: JsonPath
  onChange: (value: JsonValue | undefined) => void
}) {
  const env = useEditorEnv()
  const path = [...base, ...field.path]
  const info = useFieldInfo(path)
  const inputId = `f-${env.nodeId}-${formatPath(path).replace(/[^A-Za-z0-9_-]/g, "_")}`
  const found = diagnosticsUnder(env.diagnostics, formatPath(path))
  const names = new Map([[env.nodeId, env.nameOf?.(env.nodeId) ?? env.nodeId]])
  const words = findingWordsFor({ spec: env.spec, tools: env.catalog.tools })

  return (
    <div className="field flex flex-col gap-1.5" data-field={formatPath(path)}>
      <div className="field-head flex items-center gap-1.5">
        <label htmlFor={inputId} className={look.label}>
          {field.label}
          {info.required && (
            <span className="required text-danger" title="required">
              {" "}
              *
            </span>
          )}
        </label>
        <HelpLink
          to={helpRef.nodeField({ type: env.nodeType, base, path: field.path })}
          label={field.label}
          testId={`help-field-${formatPath(path)}`}
        />
      </div>
      {widgetElement(field.kind, {
        field,
        value: getAt(scope, field.path),
        onChange,
        path,
        scope,
        inputId,
      })}
      {(field.help ?? info.description) && (
        <div className={cn("help", look.hint)}>{plainHelp(field.help ?? info.description)}</div>
      )}
      {found.length > 0 && (
        <ul
          className="diagnostics flex flex-col gap-1 text-xs leading-xs"
          data-testid={`diag-${formatPath(path)}`}
        >
          {found.map((d) => (
            <li
              key={`${d.code}:${d.yaml_path}:${d.message}`}
              className={cn(
                d.severity,
                d.severity === "error" ? "text-danger-text" : "text-warning-text",
              )}
            >
              {/* The step and the field by their names, never the id. */}
              <PlainDiagnostic d={d} names={names} words={words} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** A key a map suggests, with what the catalog or the document says about it. */
interface KeyInfo {
  name: string
  required: boolean
  type: string | null
  description: string | null
  /** The catalog's plain label for the key (a tool input's `title`). */
  title?: string | null
  /** Words for the values of an enum type (value → label). */
  enumLabels?: Readonly<Record<string, string>> | null
}

function fieldInfoOf(name: string, raw: JsonValue | undefined): KeyInfo {
  const spec = asObject(raw)

  return {
    name,
    required: spec.required === true,
    type: typeof spec.type === "string" ? spec.type : null,
    description: typeof spec.description === "string" ? spec.description : null,
  }
}

/** Suggested keys for a map (tool inputs, subgraph inputs, interface outputs, ctx slots). */
function useKeySuggestions(keys: KeySuggestion | undefined, scope: JsonObject): KeyInfo[] {
  const env = useEditorEnv()

  if (!keys) return []

  switch (keys.from) {
    case "toolInputs": {
      const tool = env.catalog.tools.find((t) => t.name === getAt(scope, keys.toolPath))

      return tool
        ? tool.inputs.map((i) => ({
            name: i.name,
            required: i.required,
            type: i.type,
            description: i.description ?? null,
            title: i.title ?? null,
            enumLabels: i.enum_labels ?? null,
          }))
        : []
    }

    case "subgraphInputs": {
      const sub = env.catalog.subgraphs.find((s) => s.ref === getAt(scope, keys.graphPath))

      return sub
        ? sub.inputs.map((i) => ({
            name: i.name,
            required: i.required,
            type: i.type,
            description: i.description ?? null,
            title: i.title ?? null,
            enumLabels: i.enum_labels ?? null,
          }))
        : []
    }

    case "interfaceOutputs": {
      const outputs = asObject(asObject(env.spec.interface).outputs)

      return documentRefs(env.spec).outputs.map((name) => fieldInfoOf(name, outputs[name]))
    }

    case "ctxSlots":
      return Object.entries(specContext(env.spec)).map(([slot, raw]) =>
        Object.assign(fieldInfoOf(`ctx.${slot}`, raw), { required: false }),
      )
    default:
      return unreachable(keys)
  }
}

/** What a key that is not among the suggestions is, in plain words. */
const NOT_KNOWN: Readonly<Record<KeySuggestion["from"], (key: string) => string>> = {
  toolInputs: (key) => `${key} is not an input of this tool`,
  subgraphInputs: (key) => `${key} is not an input of this ready-made flow`,
  interfaceOutputs: (key) => `${key} is not an output in the interface (Settings → Interface)`,
  ctxSlots: (key) => `${key} is not declared in context (Settings → Context)`,
}

interface InfoOfInput {
  key: string
  suggestions: readonly KeyInfo[]
  from: KeySuggestion["from"] | undefined
}

/** The info of `key`: a suggestion's, or for a ctx path below a slot, that slot's (untyped). */
function infoOf({ key, suggestions, from }: InfoOfInput): KeyInfo | null {
  const exact = suggestions.find((s) => s.name === key)

  if (exact) return exact

  if (from === "ctxSlots") {
    const slot = /^(ctx\.[A-Za-z_][A-Za-z0-9_]*)\./.exec(key)?.[1]
    const parent = slot ? suggestions.find((s) => s.name === slot) : undefined

    if (parent) return { ...parent, name: key, type: null }
  }

  return null
}

/** A name the engine accepts for a value the author names (V001). */
const PLAIN_NAME = /^[a-z][a-z0-9_]*$/

interface RenameInput {
  key: string
  next: string
}

/**
 * key → CEL value map (`input`, `set`, `output`): one row per entry. Keys come from the catalog
 * or the document (a ctx-slot dropdown for SET); each value is a `<ValueInput>` that knows the
 * type the key expects, with the key's type, required flag and description under it.
 */
function CelMapWidget({
  field,
  value,
  onChange,
  path,
  scope,
  inputId,
}: WidgetProps<FieldOf<"celMap">>) {
  const env = useEditorEnv()
  const map = asObject(value)
  const entries = Object.entries(map)
  const rows = useRowKeys(entries.length)
  const suggestions = useKeySuggestions(field.keys, scope)
  const missing = suggestions.filter((s) => s.required && !(s.name in map))
  const unused = suggestions.filter((s) => !(s.name in map))
  const from = field.keys?.from
  const testId = `field-${formatPath(path)}`

  if (from === "ctxSlots") {
    // SET: "Remember [name] as [value]"; a new name creates the value.
    return (
      <div id={inputId}>
        <RememberRows value={map} onChange={onChange} path={path} />
      </div>
    )
  }

  if (from === "toolInputs" || from === "subgraphInputs") {
    // A tool's or a ready-made flow's inputs: one plain row each, saved fields as chips.
    const own = typeof scope.save_as === "string" ? slotOfPath(scope.save_as) : null

    return (
      <div id={inputId}>
        <InputRows
          inputs={suggestions.map((s) => ({
            name: s.name,
            type: s.type ?? "string",
            required: s.required,
            title: s.title ?? null,
            description: s.description,
            enumLabels: s.enumLabels ?? null,
          }))}
          value={map}
          onChange={onChange}
          path={path}
          ownSlots={own ? [own] : []}
        />
      </div>
    )
  }

  const rename = ({ key, next }: RenameInput) => {
    if (next && next !== key && !(next in map))
      onChange(renameKey({ root: { m: map }, path: ["m"], from: key, to: next }).m)
  }

  return (
    <div className="flex flex-col gap-2" data-testid={testId} id={inputId}>
      {entries.map(([key, entry], index) => {
        const info = infoOf({ key, suggestions, from })

        return (
          <div key={rows.keys[index]} className="map-row value-map-row">
            <Combo
              id={`${inputId}-key-${index}`}
              value={key}
              options={unused.map((s) => ({ value: s.name }))}
              placeholder={field.keyLabel}
              testId={`${testId}-key-${index}`}
              onChange={(next) => rename({ key, next })}
            />
            <ValueInput
              id={`${inputId}-value-${index}`}
              value={entry}
              onChange={(next) => onChange({ ...map, [key]: next ?? "" })}
              yamlPath={yamlPathOf(env.nodeId, [...path, key])}
              locals={field.locals ?? []}
              expectedType={info?.type}
              testId={`${testId}-value-${index}`}
              ariaLabel={key}
            />
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove ${key}`}
              onClick={() => {
                const { [key]: _removed, ...rest } = map

                rows.removed(index)
                onChange(rest)
              }}
            >
              <XIcon aria-hidden="true" />
            </Button>
            {info && (info.type || info.description) && (
              <div
                className="key-hint text-xs leading-xs text-text-tertiary"
                data-testid={`${testId}-hint-${index}`}
              >
                {info.type && <code>{info.type}</code>}
                {info.required ? " · required" : " · optional"}
                {info.description ? ` · ${info.description}` : ""}
              </div>
            )}
            {from && suggestions.length > 0 && !info && (
              <div className={look.note.warning}>{NOT_KNOWN[from](key)}</div>
            )}
            {field.plainNames && !PLAIN_NAME.test(key) && (
              <div className={look.note.warning} data-testid={`${testId}-name-${index}`}>
                Name it with lowercase letters, digits and _, starting with a letter.
              </div>
            )}
          </div>
        )
      })}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            rows.added()
            onChange({
              ...map,
              [unused[0]?.name ?? freeKey(field.keyLabel.replace(/\W+/g, "_"), Object.keys(map))]:
                "",
            })
          }}
        >
          + {field.keyLabel}
        </Button>
        {missing.length > 0 && (
          <span className="text-xs leading-xs text-warning-text">
            still needed: {missing.map((m) => m.name).join(", ")}
          </span>
        )}
      </div>
    </div>
  )
}

/** key → response id map (`retry_prompts`: attempt number → response). */
function RefMapWidget({ field, value, onChange, path, inputId }: WidgetProps<FieldOf<"refMap">>) {
  const env = useEditorEnv()
  const map = asObject(value)
  const rows = useRowKeys(Object.keys(map).length)
  const refs = documentRefs(env.spec)
  const options = refOptions(field.source, refs)
  const testId = `field-${formatPath(path)}`

  return (
    <div className="flex flex-col gap-2" data-testid={testId} id={inputId}>
      {Object.entries(map).map(([key, entry], index) => (
        <div key={rows.keys[index]} className="map-row">
          <Input
            className="font-regular"
            aria-label={`${field.keyLabel} ${index + 1}`}
            type={field.integerKeys ? "number" : "text"}
            value={key}
            onChange={(e) => {
              const next = e.target.value

              if (next && !(next in map))
                onChange(renameKey({ root: { m: map }, path: ["m"], from: key, to: next }).m)
            }}
          />
          <Combo
            id={`${inputId}-value-${index}`}
            value={textOf(entry)}
            options={options.map((o) => ({ value: o }))}
            onChange={(text) => onChange({ ...map, [key]: text })}
          />
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={`Remove ${key}`}
            onClick={() => {
              const { [key]: _removed, ...rest } = map

              rows.removed(index)
              onChange(rest)
            }}
          >
            <XIcon aria-hidden="true" />
          </Button>
        </div>
      ))}
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          const numbers = Object.keys(map).flatMap((k) => {
            const n = Number(k)

            return Number.isFinite(n) ? [n] : []
          })
          const key = field.integerKeys
            ? String(Math.max(1, ...numbers) + 1)
            : freeKey("key", Object.keys(map))

          rows.added()
          onChange({ ...map, [key]: options[0] ?? "" })
        }}
      >
        + {field.keyLabel}
      </Button>
    </div>
  )
}

/** name → {type, required} (`AGENT.output`). */
function FieldSpecMapWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"fieldSpecMap">>) {
  const map = asObject(value)
  const rows = useRowKeys(Object.keys(map).length)
  const testId = `field-${formatPath(path)}`

  return (
    <div className="flex flex-col gap-2" data-testid={testId} id={inputId}>
      {Object.entries(map).map(([key, raw], index) => {
        const spec = asObject(raw)

        return (
          <div key={rows.keys[index]} className="map-row">
            <Input
              className="font-regular"
              aria-label={`${field.keyLabel} ${index + 1}`}
              value={key}
              onChange={(e) => {
                const next = e.target.value

                if (next && !(next in map))
                  onChange(renameKey({ root: { m: map }, path: ["m"], from: key, to: next }).m)
              }}
            />
            <TypeRefWidget
              field={{ kind: "typeRef", path: [key, "type"], label: "type" }}
              value={spec.type}
              onChange={(t) => onChange(setAt({ root: map, path: [key, "type"], value: t }))}
              path={[...path, key, "type"]}
              scope={map}
              inputId={`${inputId}-type-${index}`}
            />
            <label className="inline-flex items-center gap-2 text-sm text-text">
              <Checkbox
                checked={spec.required !== false}
                onCheckedChange={(on) =>
                  onChange(setAt({ root: map, path: [key, "required"], value: on }))
                }
              />{" "}
              required
            </label>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove ${key}`}
              onClick={() => {
                const { [key]: _removed, ...rest } = map

                rows.removed(index)
                onChange(rest)
              }}
            >
              <XIcon aria-hidden="true" />
            </Button>
          </div>
        )
      })}
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          rows.added()
          onChange({ ...map, [freeKey("field", Object.keys(map))]: { type: "string" } })
        }}
      >
        + {field.keyLabel}
      </Button>
    </div>
  )
}

/** A nested object (`slot`, `correlate`); an optional one can be added and removed. */
function ObjectWidget({ field, value, onChange, path }: WidgetProps<FieldOf<"object">>) {
  const env = useEditorEnv()
  const present = value !== undefined && value !== null

  if (!present) {
    return (
      <Button variant="outline" size="sm" onClick={() => onChange(field.newValue ?? {})}>
        + {field.label}
      </Button>
    )
  }

  const form = (
    <FieldsForm fields={field.fields} scope={asObject(value)} onChange={onChange} base={path} />
  )

  return (
    <fieldset className="nested">
      {field.reveal ? (
        <FormulaReveal
          storeKey={`${env.graphId}:${yamlPathOf(env.nodeId, path)}`}
          summary={field.reveal}
          testId={`field-${formatPath(path)}`}
        >
          {form}
        </FormulaReveal>
      ) : (
        form
      )}
      {field.newValue !== undefined && (
        <Button variant="destructive" size="sm" onClick={() => onChange(null)}>
          Remove {field.label}
        </Button>
      )}
    </fieldset>
  )
}

/** name → object map (`FETCH.calls`): one nested form per entry, renameable. */
function ObjectMapWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"objectMap">>) {
  const map = asObject(value)
  const rows = useRowKeys(Object.keys(map).length)

  return (
    <div className="flex flex-col gap-2" data-testid={`field-${formatPath(path)}`} id={inputId}>
      {Object.entries(map).map(([key, entry], index) => (
        <fieldset key={rows.keys[index]} className="nested">
          <legend>
            <Input
              className="font-regular"
              aria-label={`${field.keyLabel} ${index + 1}`}
              value={key}
              onChange={(e) => {
                const next = e.target.value

                if (/^[a-z][a-z0-9_]*$/.test(next) && !(next in map)) {
                  onChange(renameKey({ root: { m: map }, path: ["m"], from: key, to: next }).m)
                }
              }}
            />
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove ${key}`}
              onClick={() => {
                const { [key]: _removed, ...rest } = map

                rows.removed(index)
                onChange(rest)
              }}
            >
              <XIcon aria-hidden="true" />
            </Button>
          </legend>
          <FieldsForm
            fields={field.fields}
            scope={asObject(entry)}
            onChange={(next) => onChange({ ...map, [key]: next })}
            base={[...path, key]}
          />
        </fieldset>
      ))}
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          rows.added()
          onChange({ ...map, [freeKey("call", Object.keys(map))]: field.newValue })
        }}
      >
        + {field.keyLabel}
      </Button>
    </div>
  )
}

/** A list of objects (`CHOOSE.extra_options`): nested form per item, reorderable. */
function ObjectListWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"objectList">>) {
  const items = Array.isArray(value) ? value : []
  const rows = useRowKeys(items.length)
  const move = (from: number, delta: -1 | 1) => {
    const to = from + delta

    if (to < 0 || to >= items.length) return

    const next = [...items]
    const [item] = next.splice(from, 1)

    if (item !== undefined) next.splice(to, 0, item)

    rows.moved(from, delta)
    onChange(next)
  }

  return (
    <div className="flex flex-col gap-2" data-testid={`field-${formatPath(path)}`} id={inputId}>
      {items.map((item, index) => (
        <fieldset key={rows.keys[index]} className="nested">
          <legend>
            {field.itemLabel} {index + 1}{" "}
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Move up"
              onClick={() => move(index, -1)}
            >
              <ArrowUpIcon aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Move down"
              onClick={() => move(index, 1)}
            >
              <ArrowDownIcon aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove ${field.itemLabel} ${index + 1}`}
              onClick={() => {
                rows.removed(index)
                onChange(items.filter((_, i) => i !== index))
              }}
            >
              <XIcon aria-hidden="true" />
            </Button>
          </legend>
          <FieldsForm
            fields={field.fields}
            scope={asObject(item)}
            onChange={(next) => onChange(items.map((x, i) => (i === index ? next : x)))}
            base={[...path, index]}
          />
        </fieldset>
      ))}
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          rows.added()
          onChange([...items, field.newValue])
        }}
      >
        + {field.itemLabel}
      </Button>
    </div>
  )
}

/** The widget for a field of `kind`, looked up by the kind itself so it takes that kind's field. */
function widgetElement<K extends FieldKind>(kind: K, props: WidgetProps<FieldOf<K>>): ReactElement {
  const Widget: ComponentType<WidgetProps<FieldOf<K>>> = WIDGETS[kind]

  return <Widget {...props} />
}

/** One widget per field kind: a registry, not a type switch. */
export const WIDGETS: { [K in FieldKind]: ComponentType<WidgetProps<FieldOf<K>>> } = {
  text: TextWidget,
  longtext: LongTextWidget,
  number: NumberWidget,
  boolean: BooleanWidget,
  enum: EnumWidget,
  enumList: EnumListWidget,
  stringList: StringListWidget,
  cel: CelWidget,
  value: ValueWidget,
  reasonCodes: ReasonCodesWidget,
  idempotencyKey: IdempotencyKeyWidget,
  budget: BudgetWidget,
  confidence: ConfidenceWidget,
  duration: DurationWidget,
  intOrExpr: IntOrExprWidget,
  ctxPath: CtxPathWidget,
  ref: RefWidget,
  typeRef: TypeRefWidget,
  tool: ToolWidget,
  toolList: ToolListWidget,
  subgraph: SubgraphWidget,
  eventSource: EventSourceWidget,
  hintList: HintListWidget,
  outcome: OutcomeWidget,
  celMap: CelMapWidget,
  refMap: RefMapWidget,
  fieldSpecMap: FieldSpecMapWidget,
  object: ObjectWidget,
  objectMap: ObjectMapWidget,
  objectList: ObjectListWidget,
}
