import { cn } from "@/shared/lib/cn"

/** One count in the header's strip; Passed and Failed take their tone, Failed only when some did. */
export function Stat({
  label,
  value,
  tone,
}: {
  label: string
  value: number
  tone?: "passed" | "failed"
}) {
  const failing = tone === "failed" && value > 0

  return (
    <div
      className={cn(
        "flex w-[88px] flex-col gap-0.5 border-l border-border px-4 py-2 first:border-l-0",
        tone === "passed" && "is-passed",
        tone === "failed" && "is-failed",
        failing && "bg-danger-bg",
      )}
    >
      <dt className={cn("text-xs leading-xs text-text-tertiary", failing && "text-danger-text")}>
        {label}
      </dt>
      <dd
        className={cn(
          "m-0 text-lg leading-6 font-semibold text-text tabular-nums",
          tone === "passed" && "text-success-text",
          failing && "text-danger-text",
        )}
      >
        {value}
      </dd>
    </div>
  )
}
