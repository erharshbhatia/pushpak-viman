/**
 * DECIDE's rules inside the node: "When [condition] → Result
 * [value]", one row per rule, first match wins; "Otherwise" last; "If information is missing"
 * at the bottom. The policy behind it is created and named after the step on the first edit,
 * rule ids are generated, and a result's type follows its values (`rules.ts`); the decision is
 * saved automatically under the step's name. A table shared with other steps says so.
 */
import { ArrowDownIcon, ArrowUpIcon, XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { humanise, specNodes } from "@/entities/flow"
import {
  addOtherwise,
  addRule,
  celText,
  hasOtherwise,
  moveRow,
  policyTable,
  setThen,
  withTable,
  type PolicyRow,
  type PolicyTable,
} from "@/pages/draft/model/settings/policy-table"
import { asObject, type JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"

import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import { valueWords, whenWords } from "../../../model/editors/decide/rule-summary"
import {
  columnId,
  newPolicy,
  policyIdFor,
  withInferredTypes,
} from "../../../model/editors/decide/rules"
import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import { useWordedScope } from "../../../model/editors/scope"
import type { NodeEditorProps } from "../../../model/editors/types"
import { ValueInput } from "../../values/ValueInput"
import { ConditionField } from "../edges/ConditionField"

const PLAIN = new Set(["string", "bool", "int", "decimal"])

/** The details toggle's words: hide, or show (saying when there are more results). */
function detailsLabel(open: boolean, columns: number): string {
  if (open) return "Hide details"

  return columns > 1 ? "Show details (more results)" : "Show details"
}

interface CellsInput {
  then: JsonObject
  rowLabel: string
  onThen: (then: JsonObject) => void
  testId: string
}

/** A DECIDE's rules: when each row holds, the result it gives. */
export function RulesEditor({ nodeId, config, onChange }: NodeEditorProps) {
  const env = useEditorEnv()
  const write = useNodeWriter(onChange)
  const policyId = policyIdFor({ nodeId, config, spec: env.spec })
  const stored = asObject(env.spec.policies)[policyId]
  const policy = stored === undefined ? newPolicy() : asObject(stored)
  const table = policyTable(policy)
  const output = asObject(policy.output)
  const users = specNodes(env.spec).filter(
    (node) => node.id !== nodeId && node.type === "DECIDE" && node.stored.policy === policyId,
  )
  const [newColumn, setNewColumn] = useState("")
  const fields = useWordedScope()
  // Rows open on click; a rule with no condition yet (a new one) starts open.
  const [openRows, setOpenRows] = useState<ReadonlySet<string>>(new Set())
  // Results beyond the first (a reason, a route…) and adding one are details, not the main form.
  const [details, setDetails] = useState(false)
  const toggleRow = (key: string) =>
    setOpenRows((s) => {
      const next = new Set(s)

      if (!next.delete(key)) next.add(key)

      return next
    })

  const save = (next: JsonObject) => {
    const typed = withInferredTypes(next)

    write(
      { ...config, policy: policyId },
      {
        refresh: true,
        spec: (spec) => ({ ...spec, policies: { ...asObject(spec.policies), [policyId]: typed } }),
      },
    )
  }
  const setTable = (next: PolicyTable) => save(withTable(policy, next))
  const setRow = (index: number, row: PolicyRow) =>
    setTable({ ...table, rows: table.rows.map((r, i) => (i === index ? row : r)) })
  const pinned = hasOtherwise(table.rows)
  const ordered = pinned ? table.rows.length - 1 : table.rows.length

  const cells = ({ then, rowLabel, onThen, testId }: CellsInput) =>
    table.columns.slice(0, details ? undefined : 1).map((column) => {
      const declared = asObject(output[column]).type
      const type = typeof declared === "string" ? declared : null

      return (
        <label key={column} className="rule-cell">
          <span className="text-xs leading-xs text-text-tertiary">{humanise(column)}</span>
          <ValueInput
            id={`${testId}-${column}`}
            value={then[column]}
            onChange={(value) => onThen(setThen({ then, column, value }))}
            yamlPath={`policies.${policyId}.${rowLabel}.then.${column}`}
            expectedType={type && !PLAIN.has(type) ? type : null}
            modes={
              type && !PLAIN.has(type) ? undefined : ["text", "number", "bool", "field", "formula"]
            }
            startMode="text"
            testId={`${testId}-${column}`}
            ariaLabel={`${rowLabel} ${humanise(column)}`}
          />
        </label>
      )
    })

  return (
    <div className="rules" data-testid="rules">
      <div className="field-head">
        <span className="field-label">Rules</span>
        <span className="text-xs leading-xs text-text-tertiary">
          The first rule that matches decides.
        </span>
      </div>
      {users.length > 0 && (
        <div className={look.note.warning}>
          These rules are shared with {users.map(({ id }) => id).join(", ")}: a change here changes
          them there too.
        </div>
      )}
      <ol className="rule-rows">
        {table.rows.map((row, index) => {
          const otherwise = pinned && index === table.rows.length - 1
          const testId = otherwise ? "rule-otherwise" : `rule-${index}`
          const rowKey = row.id || String(index)
          const open = openRows.has(rowKey) || (!otherwise && celText(row.when).trim() === "")
          const first = table.columns[0]
          const summary = `${otherwise ? "Otherwise" : `When ${whenWords(celText(row.when), fields)}`} → ${
            first ? valueWords(row.then[first]) : "no result"
          }`

          return (
            <li key={row.id || index} className="rule-row" data-testid={testId} data-open={open}>
              <div className="rule-summary flex flex-wrap items-center gap-x-2 gap-y-1.5">
                <Button
                  variant="link"
                  size="sm"
                  className="rule-toggle"
                  aria-expanded={open}
                  data-testid={`${testId}-toggle`}
                  onClick={() => toggleRow(rowKey)}
                >
                  <span aria-hidden>{open ? "▾" : "▸"}</span> {index + 1}. {summary}
                </Button>
              </div>
              {open && (
                <>
                  <div className="rule-when">
                    {otherwise ? (
                      <strong>Otherwise</strong>
                    ) : (
                      <ConditionField
                        id={`rule-${nodeId}-${index}`}
                        value={celText(row.when)}
                        onChange={(when) => setRow(index, { ...row, when })}
                        yamlPath={`policies.${policyId}.rules[${index}].when`}
                        lead="when"
                        testId={`${testId}-when`}
                      />
                    )}
                  </div>
                  <div className="rule-then">
                    <span aria-hidden>→</span>
                    {cells({
                      then: row.then,
                      rowLabel: otherwise ? "otherwise" : `rule ${index + 1}`,
                      onThen: (then) => setRow(index, { ...row, then }),
                      testId,
                    })}
                  </div>
                  {!otherwise && (
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Move rule ${index + 1} up`}
                        disabled={index === 0}
                        onClick={() =>
                          setTable({
                            ...table,
                            rows: moveRow({ rows: table.rows, index, delta: -1 }),
                          })
                        }
                      >
                        <ArrowUpIcon aria-hidden="true" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Move rule ${index + 1} down`}
                        disabled={index >= ordered - 1}
                        onClick={() =>
                          setTable({
                            ...table,
                            rows: moveRow({ rows: table.rows, index, delta: 1 }),
                          })
                        }
                      >
                        <ArrowDownIcon aria-hidden="true" />
                      </Button>
                    </div>
                  )}
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={otherwise ? "Remove otherwise" : `Remove rule ${index + 1}`}
                    onClick={() =>
                      setTable({ ...table, rows: table.rows.filter((_, i) => i !== index) })
                    }
                  >
                    <XIcon aria-hidden="true" />
                  </Button>
                </>
              )}
            </li>
          )
        })}
      </ol>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <Button
          variant="outline"
          size="sm"
          data-testid="rule-add"
          onClick={() => setTable({ ...table, rows: addRule(table.rows) })}
        >
          + Add a rule
        </Button>
        {!pinned && (
          <Button
            variant="outline"
            size="sm"
            data-testid="rule-add-otherwise"
            onClick={() => setTable({ ...table, rows: addOtherwise(table.rows) })}
          >
            + Otherwise
          </Button>
        )}
      </div>
      <div className="rule-row rule-unknown" data-testid="rule-unknown">
        <strong>If information is missing</strong>{" "}
        {table.onUnknown === null ? (
          <span className="text-xs leading-xs text-text-tertiary">
            the step takes its “If information it needs is missing” way out.{" "}
            <Button
              variant="link"
              size="sm"
              data-testid="rule-unknown-values"
              onClick={() => setTable({ ...table, onUnknown: {} })}
            >
              use these results instead
            </Button>
          </span>
        ) : (
          <>
            <div className="rule-then">
              {cells({
                then: table.onUnknown,
                rowLabel: "if missing",
                onThen: (onUnknown) => setTable({ ...table, onUnknown }),
                testId: "rule-unknown",
              })}
            </div>
            <Button
              variant="link"
              size="sm"
              onClick={() => setTable({ ...table, onUnknown: null })}
            >
              take the way out instead
            </Button>
          </>
        )}
      </div>
      <Button
        variant="link"
        size="sm"
        aria-expanded={details}
        data-testid="rule-details"
        onClick={() => setDetails((d) => !d)}
      >
        {detailsLabel(details, table.columns.length)}
      </Button>
      {details && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs leading-xs">
          <Input
            className="font-regular"
            aria-label="another result"
            placeholder="another result, e.g. Priority"
            value={newColumn}
            data-testid="rule-column-name"
            onChange={(e) => setNewColumn(e.target.value)}
          />
          <Button
            variant="outline"
            size="sm"
            data-testid="rule-column-add"
            disabled={newColumn.trim() === ""}
            onClick={() => {
              const id = columnId(newColumn, table.columns)

              save({ ...policy, output: { ...output, [id]: { type: "string", required: true } } })
              setNewColumn("")
            }}
          >
            + Add
          </Button>
        </div>
      )}
    </div>
  )
}
