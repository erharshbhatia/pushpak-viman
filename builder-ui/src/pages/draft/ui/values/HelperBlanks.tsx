/**
 * A helper's blanks: the list and field pickers each kind takes, the "only the items where…"
 * condition and the sort and field of a picked item.
 */
import { useId, useMemo } from "react"

import { humanise } from "@/entities/flow"
import { isOneOf } from "@/shared/lib/guards"
import { unreachable } from "@/shared/lib/unreachable"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { itemFields } from "../../model/conditions"
import { useEditorEnv } from "../../model/editors/env"
import { scopeVocabulary } from "../../model/editors/scope"
import type { HelperEnv } from "../../model/values/helper-env"
import { CONVERT_LABELS, CONVERT_TARGETS, ITEM, type Helper } from "../../model/values/helpers"
import { itemFieldChoices } from "../../model/values/item-field-choices"
import { FieldPicker } from "./FieldPicker"
import { ConditionBox, IfElseBlanks, OperandInput } from "./IfElseBlanks"

function ListPicker({
  env,
  value,
  label,
  testId,
  onChange,
}: {
  env: HelperEnv
  value: string
  label: string
  testId: string
  onChange: (path: string) => void
}) {
  return (
    <label className="value-helper-blank">
      <span>{label}</span>
      <FieldPicker
        id={`${env.id}-${testId}`}
        value={value}
        locals={env.locals}
        testId={testId}
        ariaLabel={label}
        onChange={onChange}
      />
    </label>
  )
}

/**
 * A field of the list's items, picked by its title ("Customer ID") from the catalog's type; a
 * field already stored that the type does not list stays visible. Typing is only the fallback
 * when the list's item type is not known.
 */
function ItemFieldSelect({
  env,
  list,
  value,
  label,
  noneLabel,
  possessive = "",
  testId,
  onChange,
}: {
  env: HelperEnv
  list: string
  value: string | null
  label: string
  noneLabel: string
  possessive?: string
  testId: string
  onChange: (field: string | null) => void
}) {
  const editor = useEditorEnv()
  const choices = useMemo(
    () =>
      itemFieldChoices({
        listType: env.fields.find((f) => f.path === list)?.type ?? null,
        spec: editor.spec,
        vocabulary: scopeVocabulary(editor.catalog),
      }),
    [env.fields, list, editor.spec, editor.catalog],
  )
  const stored = value ?? ""
  const shown =
    stored !== "" && !choices.some((c) => c.name === stored)
      ? [...choices, { name: stored, title: humanise(stored) }]
      : choices
  const write = (text: string) => onChange(text.trim() === "" ? null : text.trim())

  return (
    <label className="value-helper-blank">
      <span>{label}</span>
      {shown.length === 0 ? (
        <Input
          className="min-w-40 flex-1 font-regular"
          value={stored}
          data-testid={testId}
          onChange={(e) => write(e.target.value)}
        />
      ) : (
        <OptionSelect
          className="min-w-0 flex-1 font-regular"
          value={stored}
          data-testid={testId}
          aria-label={label}
          options={[
            { value: "", label: noneLabel },
            ...shown.map((c) => ({ value: c.name, label: `${possessive}${c.title}` })),
          ]}
          onValueChange={write}
        />
      )}
    </label>
  )
}

/** The blanks of one helper, by its kind. */
export function HelperBlanks({
  helper,
  env,
  testId,
  onHelper,
}: {
  helper: Helper
  env: HelperEnv
  testId: string
  onHelper: (helper: Helper) => void
}) {
  const toId = useId()

  switch (helper.kind) {
    case "pick": {
      const where = helper.where

      return (
        <div className="value-helper-blanks">
          <ListPicker
            env={env}
            value={helper.list}
            label={helper.which === "first" ? "First item of" : "Last item of"}
            testId={`${testId}-list`}
            onChange={(list) => onHelper({ ...helper, list })}
          />
          <label className="inline-flex items-center gap-2 text-sm text-text">
            <Checkbox
              checked={where !== null}
              data-testid={`${testId}-only-where`}
              onCheckedChange={(on) =>
                onHelper({
                  ...helper,
                  where: on ? { variable: ITEM, condition: null } : null,
                })
              }
            />{" "}
            only the items where…
          </label>
          {where && (
            <ConditionBox
              env={env}
              fields={itemFields({
                fields: env.fields,
                listPath: helper.list,
                variable: where.variable,
                where: where.condition,
              })}
              condition={where.condition}
              testId={`${testId}-where`}
              onCondition={(condition) => onHelper({ ...helper, where: { ...where, condition } })}
            />
          )}
          <ItemFieldSelect
            env={env}
            list={helper.list}
            value={helper.sortBy}
            label="Sorted by (optional)"
            noneLabel="— as they come —"
            testId={`${testId}-sort`}
            onChange={(sortBy) => onHelper({ ...helper, sortBy })}
          />
          <ItemFieldSelect
            env={env}
            list={helper.list}
            value={helper.field}
            label="Then take its (optional)"
            noneLabel="— the whole item —"
            possessive={helper.which === "first" ? "First item’s " : "Last item’s "}
            testId={`${testId}-field`}
            onChange={(field) => onHelper({ ...helper, field })}
          />
        </div>
      )
    }

    case "except":
      return (
        <div className="value-helper-blanks">
          <ListPicker
            env={env}
            value={helper.list}
            label="Items of"
            testId={`${testId}-list`}
            onChange={(list) => onHelper({ ...helper, list })}
          />
          <ListPicker
            env={env}
            value={helper.other}
            label="not already in"
            testId={`${testId}-other`}
            onChange={(other) => onHelper({ ...helper, other })}
          />
        </div>
      )
    case "without":
    case "append":
      return (
        <div className="value-helper-blanks">
          {helper.kind === "append" && (
            <OperandInput
              env={env}
              value={helper.item}
              label="Add"
              testId={`${testId}-item`}
              onChange={(item) => onHelper({ ...helper, item })}
            />
          )}
          <ListPicker
            env={env}
            value={helper.list}
            label={helper.kind === "append" ? "to the list" : "The list"}
            testId={`${testId}-list`}
            onChange={(list) => onHelper({ ...helper, list })}
          />
          {helper.kind === "without" && (
            <OperandInput
              env={env}
              value={helper.item}
              label="without"
              testId={`${testId}-item`}
              onChange={(item) => onHelper({ ...helper, item })}
            />
          )}
        </div>
      )
    case "count":
      return (
        <div className="value-helper-blanks">
          <ListPicker
            env={env}
            value={helper.list}
            label="Number of items in"
            testId={`${testId}-list`}
            onChange={(list) => onHelper({ ...helper, list })}
          />
        </div>
      )
    case "convert":
      return (
        <div className="value-helper-blanks">
          <ListPicker
            env={env}
            value={helper.field}
            label="Convert"
            testId={`${testId}-list`}
            onChange={(field) => onHelper({ ...helper, field })}
          />
          <div className="value-helper-blank">
            <label htmlFor={toId} className="value-helper-word">
              to
            </label>
            <OptionSelect
              id={toId}
              className="min-w-0 flex-1 font-regular"
              value={helper.to}
              data-testid={`${testId}-to`}
              options={CONVERT_TARGETS.map((to) => ({ value: to, label: CONVERT_LABELS[to] }))}
              onValueChange={(to) => {
                if (isOneOf(CONVERT_TARGETS, to)) onHelper({ ...helper, to })
              }}
            />
          </div>
        </div>
      )
    case "plus":
      return (
        <div className="value-helper-blanks">
          <ListPicker
            env={env}
            value={helper.field}
            label="The number in"
            testId={`${testId}-list`}
            onChange={(field) => onHelper({ ...helper, field })}
          />
          <label className="value-helper-blank" htmlFor={`${testId}-n`}>
            <span>plus</span>
            <Input
              id={`${testId}-n`}
              className="min-w-40 flex-1 font-regular"
              inputMode="decimal"
              value={helper.n}
              data-testid={`${testId}-n`}
              onChange={(e) => onHelper({ ...helper, n: e.target.value.trim() })}
            />
          </label>
        </div>
      )
    case "ifelse":
      return <IfElseBlanks helper={helper} env={env} testId={testId} onHelper={onHelper} />
    default:
      return unreachable(helper)
  }
}
