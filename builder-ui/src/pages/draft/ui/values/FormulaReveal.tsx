/**
 * "Show formula" (authors never see ids, codes or formulas by default): wraps the raw
 * input of one field. Collapsed it says in plain words what the field holds and offers a link;
 * open it shows the raw control (formula, pattern, check) exactly as before, nothing removed.
 * Open or closed is remembered per browser and field.
 */
import type { ReactNode } from "react"

import { useStoredState, type StorageCodec } from "@/shared/hooks/use-stored-state"
import { Button } from "@/shared/ui/button"

const KEY = "bui.formula-open."

/** Open is stored as "1"; closed removes the key. */
const OPEN_CODEC: StorageCodec<boolean> = {
  read: (raw) => raw === "1",
  write: (open) => (open ? "1" : null),
}

export interface FormulaRevealProps {
  /** Where the field sits (remembered per field). */
  storeKey: string
  /** What the field holds, in plain words ("Set by a formula"). */
  summary: string
  /** Prefix of the data-testids of the wrapper and the link. */
  testId?: string | undefined
  children: ReactNode
}

/** Keyed by the field, so moving to another step re-reads what was remembered. */
export function FormulaReveal(props: FormulaRevealProps) {
  return <Reveal key={props.storeKey} {...props} />
}

function Reveal({ storeKey, summary, testId, children }: FormulaRevealProps) {
  const [open, setOpen] = useStoredState({ key: KEY + storeKey, codec: OPEN_CODEC })
  const toggle = () => setOpen(!open)

  return (
    <div
      className="formula-reveal"
      data-open={open}
      data-testid={testId ? `${testId}-reveal` : undefined}
    >
      {!open && <span className="formula-summary text-text-tertiary">{summary}</span>}
      <Button
        variant="link"
        size="sm"
        aria-expanded={open}
        data-testid={testId ? `${testId}-show-formula` : undefined}
        onClick={toggle}
      >
        {open ? "Hide formula" : "Show formula"}
      </Button>
      {open && <div className="formula-body">{children}</div>}
    </div>
  )
}
