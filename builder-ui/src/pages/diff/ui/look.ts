/**
 * How each kind of change looks in the change list and the developer details: its symbol, the
 * round marker beside a plain line, and the colour of its symbol in the monospace lists.
 */
import type { ChangeKind } from "@/entities/flow"

interface KindLook {
  symbol: string
  marker: string
  text: string
}

export const KIND_LOOK = {
  added: {
    symbol: "+",
    marker: "border-success-border bg-success-bg text-success-text",
    text: "text-success-text",
  },
  removed: {
    symbol: "−",
    marker: "border-danger-border bg-danger-bg text-danger-text",
    text: "text-danger-text",
  },
  changed: {
    symbol: "~",
    marker: "border-warning-border bg-warning-bg text-warning-text",
    text: "text-warning-text",
  },
} satisfies Record<ChangeKind, KindLook>
