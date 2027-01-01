/**
 * Policies (graph-format §7) as decision tables: the output fields are the columns, each rule
 * a row (`id`, `when`, one cell per output), ordered (first match wins). A last rule with
 * `when: true` is pinned at the bottom as "Otherwise"; `on_unknown` is the "If data is
 * missing" row. Each `then` cell is typed by its output (text, a dropdown for an enum, a
 * checkbox for bool, a number; ƒ switches a cell to a formula). Every formula cell
 * and every `when` is checked live (`POST /validate/expression`) in the scope of the unsaved
 * document; findings read in plain words.
 */
import { ArrowDownIcon, ArrowUpIcon } from "@phosphor-icons/react"
import { useCallback, useMemo, useState } from "react"

import {
  useFieldCheck,
  useNamedTypes,
  dataScope,
  wordScope,
  mapSection,
  removeEntry,
  withKey,
  SECTION_HELP,
  PlainDiagnostic,
} from "@/entities/flow"
import { HelpLink, helpRef } from "@/features/help"
import { renameSettingsName } from "@/pages/draft/model/graph/rename"
import { ConditionBuilder } from "@/pages/draft/ui/conditions/ConditionBuilder"
import { useApi } from "@/shared/api/builder/api-context"
import type { FieldCheck } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { useLatest } from "@/shared/hooks/use-latest"
import { cn } from "@/shared/lib/cn"
import { defined } from "@/shared/lib/defined"
import { asObject, canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"

import "@/pages/draft/ui/values/values.css"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"
import { Toggle } from "@/shared/ui/toggle"

import {
  addOtherwise,
  addRule,
  celFromText,
  celText,
  cellKindOf,
  columnTypes,
  enumMismatch,
  hasOtherwise,
  moveRow,
  policyTable,
  readCell,
  setThen,
  withOutput,
  withoutColumn,
  withTable,
  writeCell,
  type CellKind,
  type CellState,
  type PolicyRow,
  type PolicyTable,
} from "../../../model/settings/policy-table"
import { useItemKeys } from "../../../model/use-item-keys"
import { AddEntry, Field, FieldSpecTable, KeyName, Panel, RemoveButton } from "../widgets"
import type { PanelProps } from "./props"

/** Policies: each one's output fields and its rules as a decision table. */
export function PoliciesPanel({ spec, onChange, scope }: PanelProps) {
  const policies = mapSection(spec, "policies")
  const update = (next: JsonObject) =>
    onChange(withKey({ document: spec, key: "policies", value: next }))

  return (
    <Panel
      title="Policies"
      help={SECTION_HELP.policies}
      helpRef={helpRef.section({ section: "policies" })}
    >
      {Object.entries(policies).map(([name, raw]) => {
        const policy = asObject(raw)
        const table = policyTable(policy)
        const setPolicy = (next: JsonObject) => update({ ...policies, [name]: next })

        return (
          <div key={name} className="settings-card" data-testid={`policy-${name}`}>
            <div className="settings-row">
              <KeyName
                name={name}
                map={policies}
                onRename={(_, to) =>
                  onChange(renameSettingsName({ spec, kind: "policies", from: name, to }))
                }
                ariaLabel="policy name"
              />
              <RemoveButton
                onClick={() => update(removeEntry(policies, name))}
                label="Remove policy"
              />
            </div>
            <Field
              label="Output fields"
              helpRef={helpRef.section({ section: "policies", field: "output" })}
              group
            >
              <FieldSpecTable
                value={policy.output}
                typeOptions={scope.typeOptions}
                onChange={(output, change) => setPolicy(withOutput({ policy, output, change }))}
              />
            </Field>
            <DecisionTable
              name={name}
              table={table}
              types={columnTypes(policy, table.columns)}
              document={spec}
              onChange={(next) => setPolicy(withTable(policy, next))}
            />
          </div>
        )
      })}
      <AddEntry
        map={policies}
        base="policy"
        initial={{
          output: { result: { type: "bool", required: true } },
          rules: [{ id: "R1", when: "true", then: { result: true } }],
          on_unknown: null,
        }}
        onChange={update}
        label="Add policy"
      />
    </Panel>
  )
}

interface ThenCellsInput {
  values: JsonObject
  labelOf: (column: string) => string
  pathOf: (column: string) => string
  onThen: (then: JsonObject) => void
}

function DecisionTable({
  name,
  table,
  types,
  document,
  onChange,
}: {
  name: string
  table: PolicyTable
  types: Readonly<Record<string, string | null>>
  document: JsonObject
  onChange: (table: PolicyTable) => void
}) {
  const rowKeys = useItemKeys(table.rows)
  const setRows = (rows: PolicyRow[]) => onChange({ ...table, rows })
  const setRow = (index: number, row: PolicyRow) =>
    setRows(table.rows.map((r, i) => (i === index ? row : r)))
  const unknown = table.onUnknown
  const pinned = hasOtherwise(table.rows)
  const ordered = pinned ? table.rows.length - 1 : table.rows.length
  const kinds = Object.fromEntries(table.columns.map((c) => [c, cellKindOf(types[c])]))

  const thenCells = ({ values, labelOf, pathOf, onThen }: ThenCellsInput) =>
    table.columns.map((c) => (
      <td key={c} className={cn("then-cell", table.undeclared.includes(c) && "undeclared")}>
        <ThenCell
          kind={defined(kinds[c], "kinds[c]")}
          value={values[c]}
          label={labelOf(c)}
          document={document}
          yamlPath={pathOf(c)}
          onChange={(value) => onThen(setThen({ then: values, column: c, value }))}
        />
      </td>
    ))

  const ruleRow = (row: PolicyRow, index: number) => {
    const otherwise = pinned && index === table.rows.length - 1

    return (
      <tr
        key={rowKeys[index]}
        data-testid="policy-row"
        className={otherwise ? "decision-otherwise" : undefined}
      >
        <td className="text-text-tertiary">{otherwise ? "" : index + 1}</td>
        <td>
          <Input
            className="font-mono text-sm font-regular"
            aria-label="rule id"
            value={row.id}
            onChange={(e) => setRow(index, { ...row, id: e.target.value })}
          />
        </td>
        <td>
          {otherwise ? (
            <span className="otherwise-label" data-testid="policy-otherwise">
              Otherwise{" "}
              <span className="text-xs leading-xs text-text-tertiary">
                (when no rule above matches)
              </span>
            </span>
          ) : (
            <WhenCell
              value={celText(row.when)}
              document={document}
              yamlPath={`policies.${name}.rules[${index}].when`}
              onChange={(text) => setRow(index, { ...row, when: celFromText(text) })}
            />
          )}
        </td>
        {thenCells({
          values: row.then,
          labelOf: (c) => `rule ${row.id} ${c}`,
          pathOf: (c) => `policies.${name}.rules[${index}].then.${c}`,
          onThen: (then) => setRow(index, { ...row, then }),
        })}
        <td className="nowrap">
          {!otherwise && (
            <>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="move up"
                disabled={index === 0}
                onClick={() => setRows(moveRow({ rows: table.rows, index, delta: -1 }))}
              >
                <ArrowUpIcon aria-hidden="true" />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="move down"
                disabled={index >= ordered - 1}
                onClick={() => setRows(moveRow({ rows: table.rows, index, delta: 1 }))}
              >
                <ArrowDownIcon aria-hidden="true" />
              </Button>
            </>
          )}
          <RemoveButton
            label="Remove rule"
            onClick={() => setRows(table.rows.filter((_, i) => i !== index))}
          />
        </td>
      </tr>
    )
  }

  return (
    <div className="decision-table">
      <table className="settings-table" data-testid={`policy-table-${name}`}>
        <thead>
          <tr>
            <th>#</th>
            <th>
              Rule id{" "}
              <HelpLink
                to={helpRef.section({ section: "policies", field: "rules.id" })}
                label="rule id"
              />
            </th>
            <th>
              When{" "}
              <HelpLink
                to={helpRef.section({ section: "policies", field: "rules.when" })}
                label="rule when"
              />
            </th>
            {table.columns.map((c) =>
              table.undeclared.includes(c) ? (
                <th
                  key={c}
                  className="undeclared"
                  data-testid={`undeclared-${c}`}
                  title={`${c} is not an output field of this policy: rules set it, but nothing declares or reads it.`}
                >
                  then {c} (not an output field){" "}
                  <Button
                    variant="destructive"
                    size="sm"
                    aria-label={`remove ${c} from every rule`}
                    onClick={() => onChange(withoutColumn(table, c))}
                  >
                    remove
                  </Button>
                </th>
              ) : (
                <th key={c}>
                  then {c}
                  {types[c] ? (
                    <span className="text-xs leading-xs text-text-tertiary"> ({types[c]})</span>
                  ) : null}
                </th>
              ),
            )}
            <th />
          </tr>
        </thead>
        <tbody>
          {table.rows.map(ruleRow)}
          <tr className="decision-unknown">
            <td />
            <td colSpan={2}>
              <label>
                <Checkbox
                  aria-label="if data is missing"
                  checked={unknown !== null}
                  onCheckedChange={(checked) =>
                    onChange({ ...table, onUnknown: checked ? {} : null })
                  }
                />{" "}
                If data is missing
              </label>{" "}
              <HelpLink
                to={helpRef.section({ section: "policies", field: "on_unknown" })}
                label="If data is missing"
              />
              <div className="settings-help">
                Used instead of the rules when one of them needs a value that is missing or unknown,
                so the decision never guesses.
              </div>
            </td>
            {unknown !== null ? (
              thenCells({
                values: unknown,
                labelOf: (c) => `on unknown ${c}`,
                pathOf: (c) => `policies.${name}.on_unknown.${c}`,
                onThen: (then) => onChange({ ...table, onUnknown: then }),
              })
            ) : (
              <td colSpan={table.columns.length} />
            )}
            <td />
          </tr>
        </tbody>
      </table>
      <div className="settings-row">
        <Button variant="outline" size="sm" onClick={() => setRows(addRule(table.rows))}>
          Add rule
        </Button>
        {!pinned && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => setRows(addOtherwise(table.rows))}
            data-testid="add-otherwise"
          >
            Add “Otherwise” row
          </Button>
        )}
        <span className="settings-help">
          Rules are tried top to bottom; the first that matches decides.
        </span>
        <span className="settings-help">Add an output field above to add a column.</span>
      </div>
    </div>
  )
}

/** A live check's verdict in plain words (`✓` when it compiles and resolves). */
function PlainVerdict({
  check,
  pending,
  source,
  testId,
}: {
  check: FieldCheck | undefined
  pending: boolean
  source: string
  testId?: string
}) {
  if (pending && !check) return <span className="status">checking…</span>

  if (!check) return null

  if (check.valid && check.diagnostics.length === 0)
    return (
      <span className="settings-ok" data-testid={testId} data-valid="true">
        ✓ syntax OK
      </span>
    )

  const diagnostics = textKeys(check.diagnostics, (d) => `${d.yaml_path}:${d.code}:${d.message}`)

  return (
    <ul className="settings-diagnostics" data-testid={testId} data-valid={check.valid}>
      {diagnostics.map(([key, d]) => (
        <li key={key} className={d.severity}>
          <PlainDiagnostic d={d} source={source} />
        </li>
      ))}
    </ul>
  )
}

/** Rows for a wrapping cell: one per 40 characters, up to 6. */
function rowsOf(text: string): number {
  return Math.min(6, Math.max(1, Math.ceil(text.length / 40)))
}

interface ShownCellInput {
  forced: boolean | null
  stored: CellState
  value: JsonValue | undefined
}

/**
 * What a cell shows: as stored, unless ƒ was pressed on this value (`forced`): then the
 * formula text, or the plain value (empty when the stored one is a formula).
 */
function shownCell({ forced, stored, value }: ShownCellInput): CellState {
  if (forced === null) return stored

  if (forced)
    return { literal: false, text: value === undefined || value === null ? "" : celText(value) }

  return stored.literal ? stored : { literal: true, text: "" }
}

/** One typed `then` cell; ƒ switches between the typed input and a formula. */
function ThenCell({
  kind,
  value,
  label,
  document,
  yamlPath,
  onChange,
}: {
  kind: CellKind
  value: JsonValue | undefined
  label: string
  document: JsonObject
  yamlPath: string
  onChange: (value: JsonValue | undefined) => void
}) {
  // ƒ picks the view for the value it was pressed on; an edit or an outside change re-reads.
  const [view, setView] = useState<{ formula: boolean; for: string } | null>(null)

  const stored = readCell(value, kind)
  const key = canonical(value ?? null)
  const forced = view && view.for === key ? view.formula : null
  const state = shownCell({ forced, stored, value })
  const checked = !state.literal && state.text.trim() !== "" ? state.text : ""
  const check = useFieldCheck({ kind: "expression", source: checked, document, yamlPath })
  const typo = enumMismatch(kind, state)
  const canToggle = kind.kind !== "formula"

  const write = (next: CellState) => {
    const written = writeCell({ kind, state: next, previous: value })

    setView({ formula: !next.literal, for: canonical(written ?? null) })
    onChange(written)
  }
  // Nothing is written until the author edits: ƒ only changes how the cell is shown.
  const toggle = () => setView({ formula: state.literal, for: key })

  return (
    <div className="policy-cell-wrap">
      <div className="policy-cell">
        {state.literal && kind.kind === "text" && (
          <Textarea
            className="min-h-0 font-regular"
            aria-label={label}
            rows={rowsOf(state.text)}
            placeholder="unset"
            value={state.text}
            onChange={(e) => write({ literal: true, text: e.target.value })}
          />
        )}
        {state.literal && kind.kind === "enum" && (
          <OptionSelect
            className="w-full font-regular"
            aria-label={label}
            value={state.text}
            options={[
              { value: "", label: "unset" },
              ...[...kind.options, ...(typo ? [typo] : [])].map((o) => ({ value: o, label: o })),
            ]}
            onValueChange={(text) => write({ literal: true, text })}
          />
        )}
        {state.literal && kind.kind === "bool" && (
          <Checkbox
            aria-label={label}
            checked={state.text === "true"}
            onCheckedChange={(on) => write({ literal: true, text: String(on) })}
          />
        )}
        {state.literal && kind.kind === "number" && (
          <Input
            className="font-regular"
            type="number"
            step="any"
            aria-label={label}
            placeholder="unset"
            value={state.text}
            onChange={(e) => write({ literal: true, text: e.target.value })}
          />
        )}
        {!state.literal && (
          <Textarea
            className="min-h-0 font-mono text-sm font-regular"
            aria-label={label}
            rows={rowsOf(state.text)}
            placeholder="formula, e.g. params.code"
            value={state.text}
            onChange={(e) => write({ literal: false, text: e.target.value })}
          />
        )}
        {canToggle && (
          <Toggle
            variant="outline"
            size="sm"
            className="formula-toggle font-mono"
            pressed={!state.literal}
            aria-label={`${label}: ${state.literal ? "use a formula" : "use a plain value"}`}
            title={state.literal ? "Use a formula (e.g. params.x)" : "Use a plain value"}
            onPressedChange={toggle}
          >
            ƒ
          </Toggle>
        )}
      </div>
      {typo && (
        <div className="rounded-md border border-danger-border bg-danger-bg px-2.5 py-1.5 text-xs leading-xs text-danger-text">
          {typo} is not one of {kind.kind === "enum" ? kind.options.join(", ") : ""}
        </div>
      )}
      {checked && <PlainVerdict check={check.data} pending={check.isFetching} source={checked} />}
    </div>
  )
}

const NOT_ID_CHARACTERS = /[^A-Za-z0-9_]+/g
const TRAILING_DASH = /-$/

/**
 * A rule's `when` in the condition builder (as `ConditionField` in node editors): the
 * data scope of the working document (local and catalog types), the live check through
 * `POST /validate/expression` at the rule's path, and the expression input (with its plain
 * verdict) for "Edit as expression". The `true` rule never reaches here: it is the pinned
 * "Otherwise" row.
 */
export function WhenCell({
  value,
  document,
  yamlPath,
  onChange,
}: {
  value: string
  document: JsonObject
  yamlPath: string
  onChange: (text: string) => void
}) {
  const api = useApi()
  const named = useNamedTypes()
  // Fields in words ("ECC case › Stage"), never `ctx.` paths.
  const fields = useMemo(() => {
    const types = named.data ?? []

    return wordScope({
      scope: dataScope({ spec: document, namedTypes: types }),
      spec: document,
      vocabulary: { types, valueLabels: new Map() },
    })
  }, [document, named.data])
  // The check reads the latest document without re-creating the builder on every edit.
  const latest = useLatest(document)
  const check = useCallback(
    (source: string): Promise<FieldCheck> =>
      unwrap(api.validateExpression({ source, document: latest.current, yaml_path: yamlPath })),
    [api, yamlPath, latest],
  )

  return (
    <div className="when-cell">
      <ConditionBuilder
        value={value}
        onChange={onChange}
        fields={fields}
        check={check}
        testId={`when-${yamlPath.replace(NOT_ID_CHARACTERS, "-").replace(TRAILING_DASH, "")}`}
        renderExpression={(expression) => (
          <WhenExpression {...expression} document={document} yamlPath={yamlPath} />
        )}
      />
    </div>
  )
}

/** "Edit as expression" for a `when`: the text, checked live, with the verdict in plain words. */
function WhenExpression({
  value,
  onChange,
  document,
  yamlPath,
}: {
  value: string
  onChange: (text: string) => void
  document: JsonObject
  yamlPath: string
}) {
  const check = useFieldCheck({ kind: "expression", source: value, document, yamlPath })

  return (
    <>
      <Textarea
        className="min-h-0 font-mono text-sm font-regular"
        aria-label={`when ${yamlPath}`}
        rows={rowsOf(value)}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <PlainVerdict check={check.data} pending={check.isFetching} source={value} />
    </>
  )
}
