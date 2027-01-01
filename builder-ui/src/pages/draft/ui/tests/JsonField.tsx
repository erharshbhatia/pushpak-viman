/**
 * A JSON value edited as text: changes are committed only while the text parses, so a typo
 * never corrupts the document. For the parts of a scenario without a structured editor
 * (event payloads, faults, `expect.ctx`, ...), behind an "Edit as JSON" toggle.
 */
import { useState } from "react"

import { cn } from "@/shared/lib/cn"
import { parseJson, type JsonValue } from "@/shared/lib/json"
import { Textarea } from "@/shared/ui/textarea"

/** A JSON value edited as text, committed only while the text parses. */
export function JsonField({
  value,
  onChange,
  ariaLabel,
  onValidityChange,
  invalid,
  describedBy,
  className,
}: {
  value: JsonValue
  onChange: (value: JsonValue) => void
  ariaLabel: string
  onValidityChange?: (valid: boolean) => void
  invalid?: boolean
  describedBy?: string
  /** Where it sits in its row or grid. */
  className?: string
}) {
  const [text, setText] = useState(() => JSON.stringify(value, null, 2))
  const [error, setError] = useState<string | null>(null)

  return (
    <div className={cn("json-field flex min-w-0 flex-col gap-1.5", className)}>
      <Textarea
        className="max-h-72 min-h-0 bg-gray-25 font-mono text-sm font-regular"
        aria-label={ariaLabel}
        aria-invalid={!!error || invalid || undefined}
        aria-describedby={describedBy}
        rows={Math.min(12, Math.max(2, text.split("\n").length))}
        value={text}
        onChange={(e) => {
          setText(e.target.value)

          try {
            onChange(parseJson(e.target.value))
            setError(null)
            onValidityChange?.(true)
          } catch (cause) {
            setError(cause instanceof Error ? cause.message : "not JSON")
            onValidityChange?.(false)
          }
        }}
      />
      {error && (
        <span className="text-xs leading-xs text-danger-text">
          Not saved until it is valid JSON: {error}
        </span>
      )}
    </div>
  )
}
