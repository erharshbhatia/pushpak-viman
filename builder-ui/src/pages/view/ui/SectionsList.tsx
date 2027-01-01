/** Every non-node section of the version, one line each, opening to its stored value; then the step count. */
import { CaretRightIcon } from "@phosphor-icons/react"

import { pretty, sectionSummaries, type SectionSummary, nodeIds } from "@/entities/flow"
import { isString } from "@/shared/lib/guards"
import type { JsonObject } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"

export function SectionsList({ spec }: { spec: JsonObject }) {
  const steps = nodeIds(spec).length

  return (
    <section data-testid="sections-panel" className="flex flex-col gap-1 px-5 py-4">
      <div className="flex items-baseline justify-between pb-1">
        <h2 className="text-sm leading-sm font-semibold text-text">Sections</h2>
        <span className="text-xs leading-xs text-text-tertiary">{steps} steps</span>
      </div>
      {textKeys(sectionSummaries(spec), (s) => s.name).map(([key, s]) => (
        <details key={key} className="group/section">
          <summary className="flex cursor-pointer list-none items-baseline gap-1.5 text-xs leading-5 select-none [&::-webkit-details-marker]:hidden">
            <CaretRightIcon
              aria-hidden="true"
              className="size-2.5 shrink-0 self-center text-text-tertiary transition-transform duration-120 ease-out group-open/section:rotate-90"
            />
            <code className="font-mono text-text">{s.name}</code>
            <span className="min-w-0 truncate text-text-tertiary">{describe(s)}</span>
          </summary>
          <pre className="mt-1 mb-2 max-h-[320px] overflow-auto rounded-md border border-border bg-gray-25 p-2.5 font-mono text-xs leading-xs text-gray-800">
            {pretty(s.value)}
          </pre>
        </details>
      ))}
    </section>
  )
}

function describe(s: SectionSummary): string {
  if (s.shape === "empty") return "empty"

  if (s.shape === "value") return isString(s.value) ? s.value : JSON.stringify(s.value)

  if (s.shape === "list") return `${s.size} item${s.size === 1 ? "" : "s"}`

  const names = s.keys.slice(0, 4).join(", ")

  return `${s.size}: ${names}${s.size > 4 ? ", …" : ""}`
}
