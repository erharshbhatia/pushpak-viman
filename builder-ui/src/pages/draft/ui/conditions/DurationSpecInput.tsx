/** The time of "… ago" and "… from now": a fixed amount and unit, or a parameter. */
import { useState } from "react"

import type { DurationSpec, Rule, ScopeEntry } from "@/entities/flow"
import {
  NUMBER_TEXT,
  bestUnit,
  DURATION_UNITS,
  literalSeconds,
  UNIT_LABELS,
  type DurationUnit,
} from "@/entities/flow"
import { isOneOf } from "@/shared/lib/guards"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { FieldPicker } from "./FieldPicker"

const PARAM_PREFIX = /^params\./

/** How a time is given: a fixed amount or a parameter. */
const DURATION_SOURCES = ["fixed", "param"] as const

type DurationSource = (typeof DURATION_SOURCES)[number]

/** The value cell of a time rule: a fixed time or a parameter, in a unit. */
export function DurationSpecInput({
  rule,
  fields,
  id,
  onRule,
}: {
  rule: Extract<Rule, { kind: "time" }>
  fields: readonly ScopeEntry[]
  id: string
  onRule: (rule: Rule) => void
}) {
  const d = rule.duration
  const [kind, setKind] = useState<DurationSource>(d && d.kind !== "fixed" ? "param" : "fixed")
  const seconds = d?.kind === "fixed" ? literalSeconds(d.text) : null
  const shown = seconds !== null ? bestUnit(seconds) : null
  const [amount, setAmount] = useState(shown?.amount ?? "")
  const [unit, setUnit] = useState<DurationUnit>(
    shown?.unit ?? (d?.kind === "param_unit" ? d.unit : "m"),
  )
  const paramName = d && d.kind !== "fixed" ? d.name : ""

  const setDuration = (duration: DurationSpec | null) => onRule({ ...rule, duration })
  const writeFixed = (a: string, u: DurationUnit) =>
    setDuration(
      NUMBER_TEXT.test(a.trim()) && Number(a) > 0
        ? { kind: "fixed", text: `${Number(a)}${u}` }
        : null,
    )

  return (
    <>
      <OptionSelect
        className="max-w-full min-w-0 font-regular"
        aria-label="how long"
        value={kind}
        data-testid={`${id}-duration-source`}
        options={[
          { value: "fixed", label: "a fixed time" },
          { value: "param", label: "a parameter" },
        ]}
        onValueChange={(next) => {
          if (!isOneOf(DURATION_SOURCES, next)) return

          setKind(next)
          setDuration(null)
        }}
      />
      {kind === "fixed" ? (
        <>
          <Input
            className="w-28 font-regular"
            aria-label="how many"
            inputMode="decimal"
            value={amount}
            placeholder="15"
            data-testid={`${id}-value`}
            onChange={(e) => {
              setAmount(e.target.value)
              writeFixed(e.target.value, unit)
            }}
          />
          <OptionSelect
            className="max-w-full min-w-0 font-regular"
            aria-label="unit"
            value={unit}
            data-testid={`${id}-unit`}
            options={DURATION_UNITS.map((u) => ({ value: u, label: UNIT_LABELS[u] }))}
            onValueChange={(next) => {
              if (!isOneOf(DURATION_UNITS, next)) return

              setUnit(next)
              writeFixed(amount, next)
            }}
          />
        </>
      ) : (
        <>
          <FieldPicker
            value={paramName ? `params.${paramName}` : ""}
            fields={fields}
            only="params"
            label="parameter"
            testId={`${id}-value`}
            onChange={(path) => {
              const name = path.replace(PARAM_PREFIX, "")

              if (!name) setDuration(null)
              else
                setDuration(
                  d?.kind === "param"
                    ? { kind: "param", name }
                    : { kind: "param_unit", name, unit },
                )
            }}
          />
          <OptionSelect
            className="max-w-full min-w-0 font-regular"
            aria-label="the parameter is in"
            value={d?.kind === "param" ? "text" : unit}
            data-testid={`${id}-unit`}
            options={[
              ...DURATION_UNITS.map((u) => ({ value: u, label: UNIT_LABELS[u] })),
              { value: "text", label: "a duration (like 15m)" },
            ]}
            onValueChange={(u) => {
              // The options are the units and "text" (a parameter written like `15m`).
              const picked = isOneOf(DURATION_UNITS, u) ? u : null

              if (picked) setUnit(picked)

              if (!paramName) return

              setDuration(
                picked
                  ? { kind: "param_unit", name: paramName, unit: picked }
                  : { kind: "param", name: paramName },
              )
            }}
          />
        </>
      )}
    </>
  )
}
