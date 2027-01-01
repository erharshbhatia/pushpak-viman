/**
 * The Tests tab's look, shared by the list, the
 * sections, the run report and the diagnosis card: cards, labels, notes and folds. Controls come
 * from the component library (`@/shared/ui`), never from here.
 */

/** A white card (the header, the list, a section). */
export const card = "rounded-lg border border-border bg-surface"

/** A card's small uppercase label ("Planned and taken route", "What you can do"). */
export const eyebrow =
  "m-0 text-xs leading-xs font-semibold tracking-[0.04em] text-text-tertiary uppercase"

/** A line under a field or a note in passing. */
export const hint = "m-0 text-xs leading-xs text-text-tertiary"

/** A note in a tone, between the header and the list or inside the report. */
export const note = {
  success:
    "m-0 flex flex-wrap items-center gap-2.5 rounded-md border border-success-border bg-success-bg px-3 py-2 text-sm leading-[18px] text-success-text",
  warning:
    "m-0 flex flex-wrap items-center gap-2.5 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-sm leading-[18px] text-warning-text",
  danger:
    "m-0 flex flex-wrap items-center gap-2.5 rounded-md border border-danger-border bg-danger-bg px-3 py-2 text-sm leading-[18px] text-danger-text",
  brand:
    "m-0 rounded-md border border-primary-border bg-primary-subtle px-3 py-2.5 text-sm leading-sm text-gray-700",
} as const

/** A fold's summary row ("Engineering details", "What happened"); its `<details>` is a `group`. */
export const foldSummary =
  "flex w-fit cursor-pointer list-none items-center gap-1.5 text-sm leading-[18px] font-medium text-text-secondary select-none hover:text-text [&::-webkit-details-marker]:hidden [&>svg]:size-3 [&>svg]:text-text-tertiary [&>svg]:transition-transform [&>svg]:duration-120 [&>svg]:ease-out group-open:[&>svg]:rotate-90"
