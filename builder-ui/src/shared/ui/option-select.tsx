import type * as React from "react"

import { cn } from "@/shared/lib/cn"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/shared/ui/select"

/** One choice in an `OptionSelect`. */
export interface SelectOption {
  value: string
  label: React.ReactNode
  disabled?: boolean
}

/** A labelled run of choices, drawn under a small grey heading. */
export interface SelectOptionGroup {
  group: string
  options: readonly SelectOption[]
}

export type SelectEntry = SelectOption | SelectOptionGroup

function isGroup(entry: SelectEntry): entry is SelectOptionGroup {
  return "group" in entry
}

function flatten(entries: readonly SelectEntry[]): SelectOption[] {
  return entries.flatMap((entry) => (isGroup(entry) ? [...entry.options] : [entry]))
}

function OptionItem({ option }: { option: SelectOption }) {
  return (
    <SelectItem value={option.value} disabled={option.disabled} data-value={option.value}>
      {option.label}
    </SelectItem>
  )
}

/**
 * Select with its choices given as data: the trigger shows the chosen choice's label.
 * Props other than the listed ones (id, aria-label, data-testid, className) go on the trigger.
 */
function OptionSelect({
  value,
  onValueChange,
  options,
  placeholder,
  disabled,
  size,
  className,
  ...triggerProps
}: Omit<React.ComponentProps<typeof SelectTrigger>, "value" | "onChange" | "children"> & {
  value: string
  onValueChange: (value: string) => void
  options: readonly SelectEntry[]
  /** Shown while `value` is "" and no choice has the value "". */
  placeholder?: string
  disabled?: boolean
}) {
  return (
    <Select
      value={value}
      items={flatten(options)}
      disabled={disabled}
      onValueChange={(next, { reason }) => {
        // "none" is not a pick: when the choices change, Base UI may put back the value the
        // field first had, which would silently undo what the author just chose.
        if (typeof next === "string" && reason !== "none") onValueChange(next)
      }}
    >
      <SelectTrigger
        size={size}
        className={cn("w-fit max-w-full min-w-0", className)}
        {...triggerProps}
      >
        <SelectValue placeholder={placeholder} className="truncate" />
      </SelectTrigger>
      <SelectContent className="w-auto max-w-[min(32rem,var(--available-width))] min-w-(--anchor-width)">
        {options.map((entry) =>
          isGroup(entry) ? (
            <SelectGroup key={`group:${entry.group}`}>
              <SelectLabel>{entry.group}</SelectLabel>
              {entry.options.map((option) => (
                <OptionItem key={option.value} option={option} />
              ))}
            </SelectGroup>
          ) : (
            <OptionItem key={entry.value} option={entry} />
          ),
        )}
      </SelectContent>
    </Select>
  )
}

export { OptionSelect }
