/** The value of "matches the pattern": a named pattern, or a custom regular expression. */
import { useState } from "react"

import type { Rule } from "@/entities/flow"
import { PATTERN_PRESETS, patternPreset } from "@/entities/flow"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

/** Whether `pattern` compiles as a regular expression. */
function isPattern(pattern: string): boolean {
  try {
    return new RegExp(pattern) instanceof RegExp
  } catch {
    return false
  }
}

/** The value cell of "matches the pattern". */
export function PatternInput({
  rule,
  id,
  onRule,
}: {
  rule: Extract<Rule, { kind: "matches" }>
  id: string
  onRule: (rule: Rule) => void
}) {
  const preset = patternPreset(rule.pattern)
  const [custom, setCustom] = useState(rule.pattern !== null && preset === null)
  const pattern = rule.pattern ?? ""
  const invalid = !isPattern(pattern)

  return (
    <>
      <OptionSelect
        className="max-w-full min-w-0 font-regular"
        aria-label="pattern"
        value={custom ? "custom" : (preset?.id ?? "")}
        data-testid={`${id}-value`}
        options={[
          { value: "", label: "— pick a pattern —" },
          ...PATTERN_PRESETS.map((p) => ({ value: p.id, label: p.label })),
          { value: "custom", label: "custom pattern…" },
        ]}
        onValueChange={(next) => {
          if (next === "custom") {
            setCustom(true)

            return
          }

          setCustom(false)
          const picked = PATTERN_PRESETS.find((p) => p.id === next)

          onRule({ ...rule, pattern: picked ? picked.pattern : null })
        }}
      />
      {custom && (
        <Input
          className="min-w-32 flex-1 font-regular"
          aria-label="custom pattern (regular expression)"
          value={pattern}
          placeholder="^[A-Z]{3}[0-9]+$"
          spellCheck={false}
          data-testid={`${id}-pattern-text`}
          onChange={(e) =>
            onRule({ ...rule, pattern: e.target.value === "" ? null : e.target.value })
          }
        />
      )}
      {custom && invalid && (
        <span className="text-xs leading-xs text-danger-text">not a valid pattern</span>
      )}
    </>
  )
}
