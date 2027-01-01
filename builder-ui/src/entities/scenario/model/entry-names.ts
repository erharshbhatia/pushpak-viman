/** The words for each kind of script entry, as the tests show them in their left column. */
import type { EntryKind } from "./scenario"

export const ENTRY_NAMES = {
  user: "Customer",
  expect: "Bot should be",
  advance: "Time passes",
  event: "System update",
  fault: "A system fails",
  contact: "Switch chat",
  crash: "Restart",
} satisfies Record<EntryKind, string>
