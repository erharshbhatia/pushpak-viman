/**
 * A workflow's versions (newest first) and its draft, if any, as a select: the value is
 * the number or `draft`. The New workflow page's copy picker and the detail page's Duplicate
 * dialog use it.
 */
import type { GraphOverview } from "@/shared/api/builder/dto"
import { OptionSelect, type SelectOption } from "@/shared/ui/option-select"

import { versionLabel } from "../model/copy"

export function VersionSelect({
  graph,
  value,
  onChange,
  testId = "start-copy-version",
  className,
}: {
  graph: GraphOverview
  value: string
  onChange: (value: string) => void
  testId?: string
  /** The caller's classes for the trigger (its width in the caller's layout). */
  className?: string
}) {
  const versions = graph.versions.toSorted((a, b) => b.version - a.version)
  const options: SelectOption[] = versions.map((v) => ({
    value: String(v.version),
    label: versionLabel(graph, String(v.version)),
  }))

  if (graph.draft_revision !== null)
    options.unshift({ value: "draft", label: versionLabel(graph, "draft") })

  return (
    <OptionSelect
      aria-label="Version to copy"
      data-testid={testId}
      className={className}
      value={value}
      options={options}
      onValueChange={onChange}
    />
  )
}
