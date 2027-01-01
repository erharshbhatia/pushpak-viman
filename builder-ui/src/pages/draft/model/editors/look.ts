/**
 * The step editor's look, shared by the panel
 * shell, the message field, the ways out and the field rows: sections, labels, notes and list
 * cards. Controls come from the component library (`@/shared/ui`), never from here.
 */

/** A panel section below the header: its own padding, a rule above. */
export const section = "flex flex-col gap-2.5 border-t border-border px-4.5 pt-4 pb-4.5"

/** A section's or field's bold label line. */
export const label = "text-sm leading-[18px] font-semibold text-text"

/** The line under a field. */
export const hint = "text-xs leading-xs text-text-tertiary"

/** A fold's summary row ("Reached from 1 step", "More options"). */
export const foldSummary =
  "flex cursor-pointer list-none items-center gap-2 px-4.5 py-3 text-sm leading-[18px] font-medium text-text-secondary select-none hover:text-text [&::-webkit-details-marker]:hidden"

/** A note in a tone, inside the panel. */
export const note = {
  warning:
    "rounded-md border border-warning-border bg-warning-bg px-2.5 py-1.5 text-xs leading-xs text-warning-text",
  danger:
    "rounded-md border border-danger-border bg-danger-bg px-2.5 py-1.5 text-xs leading-xs text-danger-text",
} as const

/** A card holding a list (answers, extra buttons): a strip on top, rows, an action below. */
export const listCard =
  "flex flex-col overflow-hidden rounded-md border border-border-strong bg-surface"

/** The strip of language tabs on top of a message or list card. */
export const tabStrip = "flex flex-wrap items-center gap-2 border-b border-border bg-subtle p-1"

export const listRow = "flex items-center gap-2 border-b border-border py-1 pr-1.5 pl-2.75"
