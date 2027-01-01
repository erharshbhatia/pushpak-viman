/**
 * The one "way out" dropdown, in the canvas drawer and in the node panel: the options come from
 * `exitOptions` (same words, same order), so the two never disagree.
 */

import type { ExitOption } from "@/entities/flow"
import { cn } from "@/shared/lib/cn"
import { OptionSelect, type SelectOption } from "@/shared/ui/option-select"

/** The ways out offered, the one chosen, and the select's label and classes. */
interface ExitSelectProps {
  options: readonly ExitOption[]
  value: string
  onChange: (label: string) => void
  ariaLabel: string
  testId: string
  /** Shown as the empty first option (the panel's "+ another way out…"). */
  placeholder?: string
  /** Extra classes for the select (the panel's dashed "+ another way out…"). */
  className?: string
  /** Classes for the select's width in the caller's row. */
  frameClassName?: string
}

/** A select of a step's ways out, by their words; reports the chosen way out's label. */
export function ExitSelect({
  options,
  value,
  onChange,
  ariaLabel,
  testId,
  placeholder,
  className,
  frameClassName,
}: ExitSelectProps) {
  const choices: SelectOption[] = options.map((o) => ({ value: o.label, label: o.words }))

  if (placeholder !== undefined) choices.unshift({ value: "", label: placeholder })

  return (
    <OptionSelect
      className={cn("font-regular", frameClassName, className)}
      aria-label={ariaLabel}
      value={value}
      data-testid={testId}
      options={choices}
      onValueChange={onChange}
    />
  )
}
