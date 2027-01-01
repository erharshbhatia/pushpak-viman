/**
 * A duration as a number and a unit (seconds / minutes / hours / days), or a parameter, or a
 * formula, with a plain echo of what it means ("waits 1 hour 30 minutes"). Used for
 * WAIT_TIMER's duration, timeouts, SLA, question expiry and FETCH's deadline.
 */
import { useState } from "react"

import {
  describeSeconds,
  DURATION_UNITS,
  literalSeconds,
  readDuration,
  UNIT_LABELS,
  writeAmount,
  type DurationUnit,
  cleared,
  textOf,
  humanise,
  specParams,
} from "@/entities/flow"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonValue } from "@/shared/lib/json"
import { Input } from "@/shared/ui/input"
import { OptionSelect, type SelectOption } from "@/shared/ui/option-select"

import { useEditorEnv } from "../../model/editors/env"
import { CelInput } from "../editors/widgets/CelInput"
import { FormulaReveal } from "./FormulaReveal"

import "./values.css"

type Mode = "amount" | "param" | "formula"

const MODE_TEXT = {
  amount: "Fixed time",
  param: "A time set in Settings",
  formula: "Formula",
} as const satisfies Record<Mode, string>

/** The seconds a setting's value stands for: a number as is, a duration literal read, else null. */
function secondsOf(value: JsonValue | undefined): number | null {
  if (typeof value === "number") return value

  return typeof value === "string" ? literalSeconds(value) : null
}

/** A setting's value in words for the picker: "3 days" for `72h` or 259200, else as written. */
function paramWords(value: JsonValue | undefined): string {
  const seconds = secondsOf(value)

  return seconds !== null ? describeSeconds(seconds) : textOf(value)
}

/** What the formula box starts with: the stored formula, else the stored text. */
function formulaText(state: ReturnType<typeof readDuration>, value: JsonValue | undefined): string {
  if (state.mode === "formula") return state.source

  return typeof value === "string" ? value : ""
}

/** A duration field: an amount and a unit, a setting, or a formula, with a plain echo. */
export function DurationInput({
  id,
  value,
  onChange,
  yamlPath,
  verb,
  literalOnly,
  defaultText,
  testId,
}: {
  id: string
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
  yamlPath: string
  /** Leads the echo: "waits", "times out after". */
  verb: string
  /** Only a literal is allowed (FETCH deadline): no parameter or formula. */
  literalOnly?: boolean | undefined
  /** The schema default, shown when empty. */
  defaultText?: string | undefined
  testId: string
}) {
  const env = useEditorEnv()
  const [picked, setPicked] = useState<{ mode: Mode; for: JsonValue | undefined } | null>(null)
  const [unitChoice, setUnitChoice] = useState<DurationUnit>("m")

  const state = readDuration(value)
  const stored: Mode = state.mode === "empty" ? "amount" : state.mode
  const mode = picked && picked.for === value ? picked.mode : stored
  const amount = state.mode === "amount" && mode === "amount" ? state.amount : ""
  const unit = state.mode === "amount" ? state.unit : unitChoice
  const params = specParams(env.spec)
  const modes: Mode[] = literalOnly ? ["amount"] : ["amount", "param", "formula"]

  let echo: string | null = null

  if (state.mode === "amount" && mode === "amount")
    echo = `${verb} ${describeSeconds(state.seconds)}`

  if (state.mode === "param" && mode === "param") {
    const seconds = secondsOf(params[state.name])

    // The setting by its name in words, never its key ("callback_wait").
    echo = `${verb} ${seconds !== null ? describeSeconds(seconds) : "the time"}: “${humanise(state.name)}”, set in Settings`
  }

  if (state.mode === "empty" && defaultText) {
    const seconds = literalSeconds(defaultText)

    echo = `not set: ${verb} ${seconds !== null ? describeSeconds(seconds) : defaultText} by default`
  }

  const paramOptions: SelectOption[] = [
    { value: "", label: "— a time set in Settings —" },
    ...Object.entries(params).map(([name, v]) => ({
      value: name,
      label: `${humanise(name)} (${paramWords(v)})`,
    })),
  ]

  if (state.mode === "param" && !(state.name in params)) {
    paramOptions.push({ value: state.name, label: `${humanise(state.name)} (not in Settings)` })
  }

  const write = (next: JsonValue | undefined, nextMode: Mode) => {
    setPicked({ mode: nextMode, for: next })
    onChange(next)
  }

  return (
    <div className="duration-input" data-mode={mode}>
      <div className="value-row">
        {modes.length > 1 && (
          <OptionSelect
            className="w-[150px] shrink-0 font-regular"
            aria-label="duration: how to give it"
            value={mode}
            data-testid={`${testId}-mode`}
            options={modes.map((m) => ({ value: m, label: MODE_TEXT[m] }))}
            onValueChange={(next) => {
              if (isOneOf(modes, next)) setPicked({ mode: next, for: value })
            }}
          />
        )}
        {mode === "amount" && (
          <>
            <Input
              className="w-28 font-regular"
              id={id}
              type="number"
              min={0}
              step="any"
              aria-label="amount"
              value={amount}
              data-testid={testId}
              onChange={(e) =>
                write(writeAmount({ amount: e.target.value, unit, previous: value }), "amount")
              }
            />
            <OptionSelect
              className="shrink-0 font-regular"
              aria-label="unit"
              value={unit}
              data-testid={`${testId}-unit`}
              options={DURATION_UNITS.map((u) => ({ value: u, label: UNIT_LABELS[u] }))}
              onValueChange={(next) => {
                if (!isOneOf(DURATION_UNITS, next)) return

                setUnitChoice(next)

                if (amount !== "")
                  write(writeAmount({ amount, unit: next, previous: value }), "amount")
              }}
            />
          </>
        )}
        {mode === "param" && (
          <OptionSelect
            className="min-w-0 font-regular"
            id={id}
            aria-label="parameter"
            value={state.mode === "param" ? state.name : ""}
            data-testid={`${testId}-param`}
            options={paramOptions}
            onValueChange={(next) => write(next ? `params.${next}` : cleared(value), "param")}
          />
        )}
        {mode === "formula" && (
          <FormulaReveal
            storeKey={`${env.graphId}:${yamlPath}`}
            summary="A time set by a formula"
            testId={testId}
          >
            <CelInput
              id={id}
              value={formulaText(state, value)}
              onChange={(text) => write(text.trim() === "" ? cleared(value) : text, "formula")}
              yamlPath={yamlPath}
              placeholder="e.g. duration(params.minutes + 'm')"
              testId={`${testId}-formula`}
            />
          </FormulaReveal>
        )}
      </div>
      {echo && (
        <div
          className="duration-echo text-xs leading-xs text-success-text"
          data-testid={`${testId}-echo`}
        >
          {echo}
        </div>
      )}
      {mode === "amount" && state.mode !== "amount" && state.mode !== "empty" && (
        <div className="text-xs leading-xs text-text-tertiary">
          Type an amount to replace {textOf(value)}.
        </div>
      )}
    </div>
  )
}
