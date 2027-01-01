/**
 * The if/then/else helper's blanks and the value blanks every helper uses: a condition box (the
 * condition builder), an operand, and a branch that may hold another if/then/else.
 */
import { useState } from "react"

import type { ScopeEntry } from "@/entities/flow"
import { isOneOf } from "@/shared/lib/guards"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { parseCondition, printCondition, type Condition } from "../../model/conditions"
import type { HelperEnv } from "../../model/values/helper-env"
import {
  emptyIfElse,
  type Branch,
  type HelperOperand,
  type IfElseHelper,
} from "../../model/values/helpers"
import { ConditionBuilder } from "../conditions/ConditionBuilder"
import { CelInput } from "../editors/widgets/CelInput"
import { FieldPicker } from "./FieldPicker"

/** The blanks of if/then/else: the condition and the two branches. */
export function IfElseBlanks({
  helper,
  env,
  testId,
  onHelper,
}: {
  helper: IfElseHelper
  env: HelperEnv
  testId: string
  onHelper: (helper: IfElseHelper) => void
}) {
  return (
    <div className="value-helper-blanks value-helper-ifelse">
      <span className="value-helper-word">If</span>
      <ConditionBox
        env={env}
        fields={env.fields}
        condition={helper.condition}
        testId={`${testId}-if`}
        onCondition={(condition) => onHelper({ ...helper, condition })}
      />
      <BranchInput
        env={env}
        value={helper.then}
        label="then"
        testId={`${testId}-then`}
        onChange={(then) => onHelper({ ...helper, then })}
      />
      <BranchInput
        env={env}
        value={helper.else}
        label="else"
        testId={`${testId}-else`}
        onChange={(otherwise) => onHelper({ ...helper, else: otherwise })}
      />
    </div>
  )
}

/** A condition blank: the condition builder over `fields`, read and written as a model. */
export function ConditionBox({
  env,
  fields,
  condition,
  testId,
  onCondition,
}: {
  env: HelperEnv
  fields: readonly ScopeEntry[]
  condition: Condition | null
  testId: string
  onCondition: (condition: Condition | null) => void
}) {
  const text = condition ? printCondition(condition) : ""

  return (
    <ConditionBuilder
      value={text}
      fields={fields}
      testId={testId}
      lead="if"
      check={env.check}
      onChange={(next) => {
        if (next.trim() === "") {
          onCondition(null)

          return
        }

        const parsed = parseCondition(next)

        // Written as an expression the builder can't show: keep the last one it could.
        if (parsed.ok) onCondition(parsed.condition)
      }}
      renderExpression={(expression) => (
        <CelInput
          id={`${env.id}-${testId}`}
          value={expression.value}
          onChange={expression.onChange}
          yamlPath={env.yamlPath}
          locals={env.locals}
          testId={testId}
        />
      )}
    />
  )
}

/** The kinds of value a blank takes, in the dropdown's order. */
const OPERAND_KINDS = ["text", "number", "bool", "field", "unknown", "null"] as const

type OperandKind = (typeof OPERAND_KINDS)[number]

const OPERAND_LABELS = {
  text: "text",
  number: "a number",
  bool: "yes/no",
  field: "a saved field",
  unknown: "nothing (unknown)",
  null: "empty (null)",
  ifelse: "another if … then … else",
} as const satisfies Record<OperandKind | "ifelse", string>

function operandKind(value: HelperOperand | null): OperandKind | null {
  if (!value) return null

  if (value.kind === "literal") {
    if (value.literal.kind === "string") return "text"

    return value.literal.kind === "number" ? "number" : "bool"
  }

  if (value.kind === "path") return "field"

  return value.kind
}

/** A value blank: what kind of value, then the value (text, number, yes/no, a field, …). */
export function OperandInput({
  env,
  value,
  label,
  testId,
  onChange,
  nested,
  onNested,
}: {
  env: HelperEnv
  value: HelperOperand | null
  label: string
  testId: string
  onChange: (value: HelperOperand | null) => void
  nested?: boolean
  onNested?: () => void
}) {
  const [chosen, setChosen] = useState<OperandKind>(() => operandKind(value) ?? "text")
  const kind = operandKind(value) ?? chosen
  const kinds: (OperandKind | "ifelse")[] = [...OPERAND_KINDS]

  if (onNested) kinds.push("ifelse")

  const start = (k: OperandKind): HelperOperand | null => {
    if (k === "unknown") return { kind: "unknown" }

    if (k === "null") return { kind: "null" }

    if (k === "bool") return { kind: "literal", literal: { kind: "bool", value: true } }

    if (k === "text") return { kind: "literal", literal: { kind: "string", value: "" } }

    return null
  }

  return (
    <label className="value-helper-blank">
      <span>{label}</span>
      <OptionSelect
        className="min-w-0 flex-1 font-regular"
        aria-label={`${label}: what kind of value`}
        value={nested ? "ifelse" : kind}
        data-testid={`${testId}-kind`}
        options={kinds.map((k) => ({ value: k, label: OPERAND_LABELS[k] }))}
        onValueChange={(k) => {
          if (k === "ifelse") {
            onNested?.()

            return
          }

          if (!isOneOf(OPERAND_KINDS, k)) return

          setChosen(k)
          onChange(start(k))
        }}
      />
      {!nested && kind === "text" && (
        <Input
          className="min-w-40 flex-1 font-regular"
          value={
            value?.kind === "literal" && value.literal.kind === "string" ? value.literal.value : ""
          }
          placeholder="type the text (no quotes needed)"
          data-testid={testId}
          onChange={(e) =>
            onChange({ kind: "literal", literal: { kind: "string", value: e.target.value } })
          }
        />
      )}
      {!nested && kind === "number" && (
        <Input
          className="min-w-40 flex-1 font-regular"
          inputMode="decimal"
          value={
            value?.kind === "literal" && value.literal.kind === "number" ? value.literal.text : ""
          }
          data-testid={testId}
          onChange={(e) =>
            onChange(
              e.target.value.trim() === ""
                ? null
                : { kind: "literal", literal: { kind: "number", text: e.target.value.trim() } },
            )
          }
        />
      )}
      {!nested && kind === "bool" && (
        <OptionSelect
          className="min-w-0 flex-1 font-regular"
          value={
            value?.kind === "literal" && value.literal.kind === "bool" && !value.literal.value
              ? "false"
              : "true"
          }
          data-testid={testId}
          options={[
            { value: "true", label: "Yes" },
            { value: "false", label: "No" },
          ]}
          onValueChange={(next) =>
            onChange({
              kind: "literal",
              literal: { kind: "bool", value: next === "true" },
            })
          }
        />
      )}
      {!nested && kind === "field" && (
        <FieldPicker
          id={`${env.id}-${testId}`}
          value={value?.kind === "path" ? value.path : ""}
          locals={env.locals}
          testId={testId}
          ariaLabel={label}
          onChange={(path) =>
            onChange(path.trim() === "" ? null : { kind: "path", path: path.trim() })
          }
        />
      )}
    </label>
  )
}

function BranchInput({
  env,
  value,
  label,
  testId,
  onChange,
}: {
  env: HelperEnv
  value: Branch | null
  label: string
  testId: string
  onChange: (value: Branch | null) => void
}) {
  if (value?.kind === "ifelse") {
    return (
      <div className="value-helper-nested">
        <OperandInput
          env={env}
          value={null}
          label={label}
          testId={testId}
          nested
          onNested={() => undefined}
          onChange={(operand) => onChange(operand)}
        />
        <IfElseBlanks helper={value} env={env} testId={`${testId}-ifelse`} onHelper={onChange} />
      </div>
    )
  }

  return (
    <OperandInput
      env={env}
      value={value}
      label={label}
      testId={testId}
      onChange={onChange}
      onNested={() => onChange(emptyIfElse())}
    />
  )
}
