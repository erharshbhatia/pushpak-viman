/**
 * The one-click fix under "this wait does not say which request it waits for" (V037): says in
 * plain words which reference it would use and sets it on the wait. One edit, one undo step.
 */
import { humanise } from "@/entities/flow"
import type { KeyChoice } from "@/pages/draft/model/graph/wait-key"
import { Button } from "@/shared/ui/button"

/** The fix line: the reference the wait would use, and a button that sets it. */
export function WaitKeyFixControl({
  choice,
  actName,
  onApply,
}: {
  choice: KeyChoice
  actName: string
  onApply: () => void
}) {
  return (
    <p
      className="flex flex-wrap items-center gap-2 text-xs leading-xs text-text-secondary"
      data-testid="wait-key-fix"
    >
      <span>
        Wait for the reply about{" "}
        <strong className="font-semibold text-text">
          this {humanise(choice.reference).toLowerCase()}
        </strong>{" "}
        (reference from “{actName}”)
      </span>{" "}
      <Button variant="outline" size="sm" data-testid="wait-key-fix-apply" onClick={onApply}>
        Use this
      </Button>
    </p>
  )
}
