/**
 * The condition builder's rows: an and/or group with its joins and add buttons, a rule row
 * ([field] [operator] [value]), the value cell each operator takes, and "has an item where".
 */
import { XIcon } from "@phosphor-icons/react"
import { Fragment, useMemo, useState } from "react"

import type { Group, Rule, ScopeEntry } from "@/entities/flow"
import {
  addRow,
  asRoot,
  removeAt,
  replaceRule,
  setJoin,
  type Position,
  fieldEntry,
  fieldLabel,
  fieldType,
  itemFields,
  OPERATORS,
  operatorOf,
  operatorsFor,
  typeKind,
  withField,
  withOperator,
  isComplete,
} from "@/entities/flow"
import { focusOnMount } from "@/shared/lib/focus-on-mount"
import { isOneOf } from "@/shared/lib/guards"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import * as look from "../../model/editors/look"
import { useItemKeys } from "../../model/use-item-keys"
import { CompareValue } from "./CompareValue"
import { DurationSpecInput } from "./DurationSpecInput"
import { FieldPicker } from "./FieldPicker"
import { WithinInput } from "./NumberOrParam"
import { PatternInput } from "./PatternInput"
import { ValuesInput } from "./ValuesInput"

/** What every row of a group needs: the whole tree, the scope and the test id base. */
export interface TreeProps {
  root: Group
  fields: readonly ScopeEntry[]
  testId: string
  onRoot: (root: Group) => void
  /** Inside "has an item where": the item's name, so "another field of the item…" can add one. */
  itemVariable?: string
}

/** The joins a group offers, in the dropdown's order. */
const JOINS = ["and", "or"] as const satisfies readonly Group["join"][]

function keyOf(position: Position): string {
  return position.length === 0 ? "root" : position.join("-")
}

/** One and/or group of the condition builder: its rows (nested groups, rules) and its add buttons. */
export function GroupView({
  group,
  position,
  ...tree
}: TreeProps & { group: Group; position: Position }) {
  const { root, testId, onRoot } = tree
  const key = keyOf(position)
  const isRoot = position.length === 0
  const buttonId = isRoot ? testId : `${testId}-g${key}`
  const rowKeys = useItemKeys(group.items)

  return (
    <div
      className={`condition-group${isRoot ? " root" : ""}`}
      data-testid={`${testId}-group-${key}`}
    >
      {group.negated && <span className="badge">not</span>}
      {group.items.map((item, index) => {
        const at = [...position, index]

        return (
          <Fragment key={rowKeys[index]}>
            {index > 0 && (
              <OptionSelect
                className="self-start font-regular"
                aria-label="and / or"
                value={group.join}
                data-testid={`${testId}-join-${key}-${index}`}
                options={[
                  { value: "and", label: "and" },
                  { value: "or", label: "or" },
                ]}
                onValueChange={(join) => {
                  if (isOneOf(JOINS, join)) onRoot(setJoin({ root, position, join }))
                }}
              />
            )}
            {item.kind === "group" ? (
              <GroupView {...tree} group={item} position={at} />
            ) : (
              // Keyed by field too, so a row starts afresh when its field changes.
              <RuleRow key={item.field} {...tree} rule={item} position={at} />
            )}
          </Fragment>
        )
      })}
      <div className="row condition-add flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <Button
          variant="outline"
          size="sm"
          data-testid={`${buttonId}-and`}
          onClick={() => onRoot(addRow({ root, position, join: "and" }))}
        >
          + and
        </Button>
        <Button
          variant="outline"
          size="sm"
          data-testid={`${buttonId}-or`}
          onClick={() => onRoot(addRow({ root, position, join: "or" }))}
        >
          + or
        </Button>
      </div>
    </div>
  )
}

function RuleRow({
  rule,
  position,
  root,
  fields,
  testId,
  onRoot,
  itemVariable,
}: TreeProps & { rule: Rule; position: Position }) {
  const [naming, setNaming] = useState(false)

  const id = `${testId}-rule-${keyOf(position)}`
  const type = fieldType(fields, rule.field)
  const labels = fieldEntry(fields, rule.field)?.valueLabels
  const op = operatorOf(rule)
  const operators = operatorsFor({ type, current: op, path: rule.field })
  const unfinished = rule.field !== "" && !isComplete(rule)

  const set = (next: Rule) => onRoot(replaceRule({ root, position, rule: next }))

  return (
    <div className="condition-rule" data-testid={id}>
      <div className="row flex flex-wrap items-center gap-x-2 gap-y-1.5">
        {naming && itemVariable ? (
          <Input
            className="min-w-32 flex-1 font-regular"
            aria-label="field of the item"
            placeholder="field name, e.g. status"
            ref={focusOnMount}
            data-testid={`${id}-item-field`}
            onKeyDown={(e) => {
              if (e.key === "Escape") setNaming(false)

              if (e.key !== "Enter") return

              const name = e.currentTarget.value.trim()

              if (/^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$/.test(name)) {
                setNaming(false)
                set(withField({ rule, path: `${itemVariable}.${name}`, fields }))
              }
            }}
          />
        ) : (
          <FieldPicker
            value={rule.field}
            fields={fields}
            label="field"
            testId={`${id}-field`}
            localLabel={itemVariable ? "Each item" : undefined}
            onOther={itemVariable ? () => setNaming(true) : undefined}
            onChange={(path) => set(withField({ rule, path, fields }))}
          />
        )}
        {rule.field !== "" && (
          <OptionSelect
            className="max-w-full min-w-0 font-regular"
            aria-label="operator"
            value={op}
            data-testid={`${id}-op`}
            options={operators.map((o) => ({ value: o, label: OPERATORS[o].label }))}
            onValueChange={(next) => {
              if (isOneOf(operators, next)) set(withOperator(rule, next))
            }}
          />
        )}
        {rule.field !== "" && (
          <ValueCell rule={rule} type={type} labels={labels} fields={fields} id={id} onRule={set} />
        )}
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Remove this row"
          data-testid={`${id}-remove`}
          onClick={() => onRoot(removeAt(root, position))}
        >
          <XIcon aria-hidden="true" />
        </Button>
      </div>
      {rule.kind === "items" && rule.field !== "" && (
        <ItemsWhere rule={rule} fields={fields} id={id} onRule={set} />
      )}
      {rule.field !== "" && !fieldEntry(fields, rule.field) && (
        <div className={look.note.warning}>
          {fieldLabel(rule.field)} is not saved anywhere in this workflow
        </div>
      )}
      {unfinished && (
        <div className="text-text-tertiary" data-testid={`${id}-unfinished`}>
          Finish this row: the condition is saved once every row is complete.
        </div>
      )}
    </div>
  )
}

function ValueCell({
  rule,
  type,
  labels,
  fields,
  id,
  onRule,
}: {
  rule: Rule
  type: string | null
  /** Plain labels of the field's values (the catalog's words), when it has a fixed set. */
  labels?: Readonly<Record<string, string>> | undefined
  fields: readonly ScopeEntry[]
  id: string
  onRule: (rule: Rule) => void
}) {
  const takes = OPERATORS[operatorOf(rule)].takes

  if (takes === "nothing" || rule.kind === "items") return null

  if (rule.kind === "size") {
    return (
      <Input
        className="w-28 font-regular"
        type="number"
        min={0}
        step={1}
        aria-label="number of items"
        value={rule.n ?? ""}
        data-testid={`${id}-value`}
        onChange={(e) => {
          const n = e.target.value === "" ? null : Number(e.target.value)

          onRule({ ...rule, n: n !== null && Number.isInteger(n) && n >= 0 ? n : null })
        }}
      />
    )
  }

  if (rule.kind === "in")
    return <ValuesInput rule={rule} type={type} labels={labels} id={id} onRule={onRule} />

  if (rule.kind === "compare")
    return (
      <CompareValue
        rule={rule}
        type={type}
        labels={labels}
        fields={fields}
        id={id}
        onRule={onRule}
      />
    )

  if (rule.kind === "member")
    return (
      <FieldPicker
        value={rule.list}
        fields={fields.filter((f) => ["list", "unknown"].includes(typeKind(f.type)))}
        label="list"
        testId={`${id}-value`}
        onChange={(list) => onRule({ ...rule, list })}
      />
    )

  if (rule.kind === "matches") return <PatternInput rule={rule} id={id} onRule={onRule} />

  if (rule.kind === "within")
    return <WithinInput rule={rule} fields={fields} id={id} onRule={onRule} />

  if (rule.kind === "time")
    return <DurationSpecInput rule={rule} fields={fields} id={id} onRule={onRule} />

  return null
}

/** The rows of "has an item where": a nested builder over the item's fields. */
function ItemsWhere({
  rule,
  fields,
  id,
  onRule,
}: {
  rule: Extract<Rule, { kind: "items" }>
  fields: readonly ScopeEntry[]
  id: string
  onRule: (rule: Rule) => void
}) {
  const scope = useMemo(
    () => itemFields({ fields, listPath: rule.field, variable: rule.variable, where: rule.where }),
    [fields, rule.field, rule.variable, rule.where],
  )
  const root = asRoot(rule.where)
  const onRoot = (next: Group) => onRule({ ...rule, where: next.items.length === 0 ? null : next })

  return (
    <div className="condition-items" data-testid={`${id}-where`}>
      <GroupView
        group={root}
        position={[]}
        root={root}
        fields={scope}
        testId={`${id}-where`}
        onRoot={onRoot}
        itemVariable={rule.variable}
      />
    </div>
  )
}
