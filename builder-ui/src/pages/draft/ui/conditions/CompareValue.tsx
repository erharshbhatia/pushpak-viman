/** What a rule compares with: a typed value, another field, or a parameter. */
import { useId, useState } from "react"

import type { Literal, Operand, Rule, ScopeEntry } from "@/entities/flow"
import { enumValues, literalFor, literalText, typeKind, NUMBER_TEXT } from "@/entities/flow"
import { cn } from "@/shared/lib/cn"
import { isOneOf } from "@/shared/lib/guards"
import { Input } from "@/shared/ui/input"
import { OptionSelect, type SelectOption } from "@/shared/ui/option-select"

import { SOURCES, sourceOf, type Source } from "../../model/conditions/source"
import { FieldPicker } from "./FieldPicker"
import { SuggestionList, useValueSuggestions } from "./value-suggestions"

/** The value cell of a comparison: where the value comes from, then that value. */
export function CompareValue({
  rule,
  type,
  labels,
  fields,
  id,
  onRule,
}: {
  rule: Extract<Rule, { kind: "compare" }>
  type: string | null
  labels?: Readonly<Record<string, string>> | undefined
  fields: readonly ScopeEntry[]
  id: string
  onRule: (rule: Rule) => void
}) {
  // A date or time compares with another field or a parameter: a typed text value would
  // compare a time with a string, which CEL rejects.
  const [chosen, setChosen] = useState<Source | null>(null)

  const time = typeKind(type) === "time"
  const source = sourceOf(rule.right) ?? chosen ?? (time ? "field" : "value")
  const hasParams = fields.some((f) => f.origin === "params")
  const setRight = (right: Operand | null) => onRule({ ...rule, right })
  const sourceOptions: SelectOption[] = []

  if (!time || source === "value") sourceOptions.push({ value: "value", label: "a value" })

  sourceOptions.push({ value: "field", label: "another field" })

  if (hasParams || source === "param") sourceOptions.push({ value: "param", label: "a parameter" })

  return (
    <>
      <OptionSelect
        className="max-w-full min-w-0 font-regular"
        aria-label="compare with"
        value={source}
        data-testid={`${id}-source`}
        options={sourceOptions}
        onValueChange={(next) => {
          if (!isOneOf(SOURCES, next)) return

          setChosen(next)
          setRight(null)
        }}
      />
      {source === "value" ? (
        <LiteralInput
          literal={rule.right?.kind === "literal" ? rule.right.literal : null}
          type={type}
          labels={labels}
          id={id}
          onLiteral={(literal) => setRight(literal ? { kind: "literal", literal } : null)}
        />
      ) : (
        <FieldPicker
          value={rule.right?.kind === "path" ? rule.right.path : ""}
          fields={source === "param" ? fields : fields.filter((f) => f.origin !== "params")}
          only={source === "param" ? "params" : undefined}
          label={source === "param" ? "parameter" : "other field"}
          testId={`${id}-value`}
          onChange={(path) => setRight(path ? { kind: "path", path } : null)}
        />
      )}
    </>
  )
}

function LiteralInput({
  literal,
  type,
  labels,
  id,
  onLiteral,
}: {
  literal: Literal | null
  type: string | null
  labels?: Readonly<Record<string, string>> | undefined
  id: string
  onLiteral: (literal: Literal | null) => void
}) {
  const listId = useId()
  const suggestions = useValueSuggestions()

  const kind = typeKind(type)
  const values = enumValues(type)
  const text = literal ? literalText(literal) : ""

  if (kind === "enum" && values) {
    const member = text === "" || values.includes(text)

    return (
      <>
        <OptionSelect
          className="max-w-full min-w-0 font-regular"
          aria-label="value"
          value={text}
          data-testid={`${id}-value`}
          options={[
            { value: "", label: "— pick a value —" },
            ...(member ? [] : [{ value: text, label: text }]),
            ...values.map((v) => ({ value: v, label: labels?.[v] ?? v })),
          ]}
          onValueChange={(next) => onLiteral(next === "" ? null : literalFor({ type, text: next }))}
        />
        {!member && (
          <span className="text-xs leading-xs text-danger-text">
            {text} is not one of {values.map((v) => labels?.[v] ?? v).join(", ")}
          </span>
        )}
      </>
    )
  }

  const asBool = kind === "bool" || (kind === "unknown" && literal?.kind === "bool")

  if (asBool) {
    return (
      <OptionSelect
        className="max-w-full min-w-0 font-regular"
        aria-label="value"
        value={text}
        data-testid={`${id}-value`}
        options={[
          { value: "", label: "— yes or no —" },
          { value: "true", label: labels?.true ?? "yes" },
          { value: "false", label: labels?.false ?? "no" },
        ]}
        onValueChange={(next) =>
          onLiteral(next === "" ? null : { kind: "bool", value: next === "true" })
        }
      />
    )
  }

  const numeric = kind === "number" || (kind === "unknown" && literal?.kind === "number")

  return (
    <>
      <Input
        className={cn("font-regular", numeric ? "w-28" : "flex-1 basis-48")}
        aria-label="value"
        list={numeric ? undefined : listId}
        inputMode={numeric ? "decimal" : undefined}
        value={text}
        placeholder={numeric ? "number" : "text"}
        data-testid={`${id}-value`}
        onChange={(e) =>
          onLiteral(
            e.target.value === ""
              ? null
              : literalFor({ type, text: e.target.value, previous: literal ?? undefined }),
          )
        }
      />
      {!numeric && <SuggestionList id={listId} values={suggestions} />}
      {numeric && text !== "" && !NUMBER_TEXT.test(text) && (
        <span className="text-xs leading-xs text-danger-text">enter a number</span>
      )}
    </>
  )
}
