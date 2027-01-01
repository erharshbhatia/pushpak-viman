/**
 * The one-click fix under a finding about "too many tries" (friction #5): "End after [3] tries,
 * then [hand to a person ▾]" for a loop that could run forever, or just the destination for a
 * question with no exit after its last wrong try. The number and the destination are editable;
 * Apply is one edit (one undo step, `pages/draft/model/graph/loop-fix.ts`). Plain words: no ids or
 * codes. After applying, the line says so while the document is the one the fix made; undoing
 * brings the fix back.
 */
import { useId, useState } from "react"

import type { FlowCopy } from "@/entities/flow"
import {
  applyExhaustedFix,
  applyLoopFix,
  DEFAULT_TRIES,
  destinations,
  type TriesFix,
} from "@/pages/draft/model/graph/loop-fix"
import { defined } from "@/shared/lib/defined"
import { canonical } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { hint } from "./look"

/** The Apply button's words: the tries it ends after for a loop, else "Apply". */
function applyLabel(loop: boolean, count: number): string {
  if (!loop) return "Apply"

  return `End after ${Number.isFinite(count) && count >= 1 ? count : "…"} tries`
}

/** The fix line for a "too many tries" finding: tries, destination and Apply. */
export function TriesFixControl({
  fix,
  copy,
  onApply,
}: {
  fix: TriesFix
  copy: FlowCopy
  onApply: (next: FlowCopy) => void
}) {
  const countId = useId()
  const [tries, setTries] = useState(String(DEFAULT_TRIES))
  const [chosen, setChosen] = useState<string | null>(null)
  const [made, setMade] = useState<FlowCopy | null>(null)

  const options = destinations(copy)

  if (made && canonical(made.spec) === canonical(copy.spec)) {
    return (
      <p className={hint} data-testid="tries-fix-done">
        Done: check again to see it clear.
      </p>
    )
  }

  if (options.length === 0) return null

  const dest =
    options.find((o) => o.value === chosen)?.value ?? defined(options[0], "options[0]").value
  const count = Number.parseInt(tries, 10)
  const loop = fix.kind === "loop"
  const apply = () => {
    const next = loop
      ? applyLoopFix({ copy, fix, tries: count, dest })
      : applyExhaustedFix({ copy, node: fix.node, dest })

    setMade(next)
    onApply(next)
  }

  return (
    <div
      className="flex flex-wrap items-center gap-2 text-xs leading-xs text-text-secondary"
      data-testid="tries-fix"
    >
      {loop && (
        <label className="flex items-center gap-2" htmlFor={countId}>
          <span>End after</span>
          <Input
            id={countId}
            className="w-20 font-regular"
            type="number"
            min={1}
            data-testid="tries-fix-count"
            value={tries}
            onChange={(e) => setTries(e.target.value)}
            aria-label="Number of tries"
          />
          <span>tries, then</span>
        </label>
      )}
      {!loop && <span>After too many tries, go to</span>}
      <OptionSelect
        className="w-fit font-regular"
        value={dest}
        data-testid="tries-fix-destination"
        aria-label="Where it goes after too many tries"
        onValueChange={setChosen}
        options={options.map((o) => ({ value: o.value, label: o.label }))}
      />
      <Button
        variant="outline"
        size="sm"
        data-testid="tries-fix-apply"
        disabled={loop && !(count >= 1)}
        onClick={apply}
      >
        {applyLabel(loop, count)}
      </Button>
    </div>
  )
}
