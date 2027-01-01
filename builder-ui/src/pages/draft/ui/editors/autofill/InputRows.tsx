/**
 * A tool's or a ready-made flow's inputs, one plain row each:
 * "Account ID ← Account › Account ID (automatic) · change" (labels and help from the catalog). A
 * value taken from a saved field shows as a chip
 * with "change"; any other value (or an empty one) is edited in place with only the ways of
 * giving it that fit the input's type. Required inputs always have a row; an optional one is
 * added with "+ <input>". Rows filled by `autoFillInputs` say "automatic".
 */
import { XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { FIELD_PATH, yamlPathOf, type JsonPath, humanise, labelOfPath } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import {
  inputLabel,
  isAutoValue,
  type InputSpec,
} from "../../../model/editors/autofill/auto-inputs"
import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import { formatPath } from "../../../model/graph/session"
import {
  answersOfSlot,
  choicesOfType,
  readMapping,
  slotOfValue,
} from "../../../model/values/answer-mapping"
import { useScope } from "../../values/FieldPicker"
import { ValueInput } from "../../values/ValueInput"
import { AnswerMapping } from "./AnswerMapping"

const NO_SLOTS: readonly string[] = []

/** An input's label: the catalog's title, else its name in words. */
function labelOf(input: InputSpec): string {
  return inputLabel(input, humanise)
}

/** A tool's inputs as rows: each filled from a saved value, a choice mapping or typed. */
export function InputRows({
  inputs,
  value,
  onChange,
  path,
  ownSlots = NO_SLOTS,
}: {
  inputs: readonly InputSpec[]
  value: JsonObject
  onChange: (value: JsonObject) => void
  /** The map's path in the node config (`input`, `calls.x.input`). */
  path: JsonPath
  /** Slots this node saves into (never offered as its own inputs). */
  ownSlots?: readonly string[]
}) {
  const env = useEditorEnv()
  const scope = useScope()
  const [editing, setEditing] = useState<ReadonlySet<string>>(new Set())
  const testId = `field-${formatPath(path)}`
  const known = new Set(inputs.map((i) => i.name))
  const shown = [
    ...inputs.filter((i) => i.required || i.name in value),
    ...Object.keys(value).flatMap((name): InputSpec[] =>
      known.has(name) ? [] : [{ name, type: "", required: false }],
    ),
  ]
  const optional = inputs.filter((i) => !i.required && !(i.name in value))
  const missing = inputs.filter(
    (i) => i.required && (value[i.name] === undefined || value[i.name] === ""),
  )

  return (
    <div className="input-rows" data-testid={testId}>
      {shown.map((input, index) => {
        const entry = value[input.name]
        const chip = typeof entry === "string" && FIELD_PATH.test(entry) && !editing.has(input.name)
        const auto = chip && isAutoValue({ input, value: entry, scope, spec: env.spec, ownSlots })
        // An input with fixed system choices fed by a question: match answers to choices.
        const choices = choicesOfType({ type: input.type, labels: input.enumLabels, humanise })
        const mapped = choices ? readMapping(entry) : null
        const slot = mapped?.slot ?? (choices && chip ? slotOfValue(entry) : null)
        const answers = slot ? answersOfSlot(env.spec, slot) : []
        const needsMapping =
          choices !== null &&
          answers.length > 0 &&
          (mapped !== null || answers.some((a) => !choices.some((c) => c.value === a.id)))

        // The value's cell: the matched answers, a picked field, or a value to type.
        const valueCell = () => {
          if (mapped)
            return (
              <span className="value-chip-row">
                <span className="value-chip" data-testid={`${testId}-chip-${input.name}`}>
                  ← {labelOfPath(scope, `ctx.${mapped.slot}`)} (matched to the system’s choices)
                </span>{" "}
                <Button
                  variant="link"
                  size="sm"
                  data-testid={`${testId}-change-${input.name}`}
                  onClick={() => onChange({ ...value, [input.name]: "" })}
                >
                  change
                </Button>
              </span>
            )

          if (chip)
            return (
              <span className="value-chip-row">
                <span className="value-chip" data-testid={`${testId}-chip-${input.name}`}>
                  ← {labelOfPath(scope, entry)}
                  {auto ? " (automatic)" : ""}
                </span>{" "}
                <Button
                  variant="link"
                  size="sm"
                  data-testid={`${testId}-change-${input.name}`}
                  onClick={() => setEditing(new Set([...editing, input.name]))}
                >
                  change
                </Button>
              </span>
            )

          return (
            <ValueInput
              id={`${testId}-${index}`}
              value={entry}
              onChange={(next) => onChange({ ...value, [input.name]: next ?? "" })}
              yamlPath={yamlPathOf(env.nodeId, [...path, input.name])}
              expectedType={input.type || null}
              testId={`${testId}-value-${input.name}`}
              ariaLabel={labelOf(input)}
            />
          )
        }

        return (
          <div key={input.name} className="input-row" data-testid={`${testId}-row-${input.name}`}>
            <span className="input-label" title={input.description ?? undefined}>
              {labelOf(input)}
              {input.required ? "" : " (optional)"}
            </span>
            {valueCell()}
            {needsMapping && slot && choices && (
              <AnswerMapping
                key={typeof entry === "string" ? entry : ""}
                slot={slot}
                answers={answers}
                choices={choices}
                stored={mapped?.pairs ?? null}
                onWrite={(expression) => onChange({ ...value, [input.name]: expression })}
                testId={`${testId}-mapping-${input.name}`}
              />
            )}
            {!input.required && (
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Remove ${labelOf(input)}`}
                onClick={() => {
                  const { [input.name]: _removed, ...rest } = value

                  onChange(rest)
                }}
              >
                <XIcon aria-hidden="true" />
              </Button>
            )}
            {input.description && input.type !== "" && (
              <div
                className="input-help text-xs leading-xs text-text-tertiary"
                data-testid={`${testId}-help-${input.name}`}
              >
                {input.description}
              </div>
            )}
            {input.type === "" && (
              <div className={look.note.warning}>{labelOf(input)} is not an input here</div>
            )}
          </div>
        )
      })}
      {optional.length > 0 && (
        <div className="input-add flex flex-wrap items-center gap-x-2 gap-y-1.5">
          {optional.map((input) => (
            <Button
              variant="outline"
              size="sm"
              key={input.name}
              data-testid={`${testId}-add-${input.name}`}
              onClick={() => onChange({ ...value, [input.name]: "" })}
            >
              + {labelOf(input)}
            </Button>
          ))}
        </div>
      )}
      {missing.length > 0 && (
        <div className={look.note.warning} data-testid={`${testId}-missing`}>
          Still needed: {missing.map(labelOf).join(", ")}
        </div>
      )}
    </div>
  )
}
