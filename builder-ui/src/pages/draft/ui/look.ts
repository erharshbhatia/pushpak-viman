/**
 * The draft editor frame's look, shared by its header, banners,
 * validation list and the start screens: cards, labels, notes and headings. Controls come from
 * the component library (`@/shared/ui`), never from here.
 */

/** A framed box around a group of fields. */
export const card = "rounded-lg border border-border bg-surface"

/** A field's label line ("Name", "Version"). */
export const label = "text-sm leading-[18px] font-medium text-text"

/** A small label above a control in a row ("Version", "Kind"). */
export const smallLabel = "text-xs leading-xs font-medium text-text-secondary"

/** A quiet help line under a control. */
export const hint = "text-xs leading-xs text-text-tertiary"

/** Secondary body text. */
export const muted = "text-sm leading-sm text-text-secondary"

/** A text link in the primary colour. */
export const link = "font-medium text-primary hover:underline"

/** An id or a file name, monospaced. */
export const code = "font-mono text-xs"

/** A one-line note in a tone, with an icon in front. */
export const note = {
  warning:
    "flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-sm leading-sm text-warning-text",
  danger:
    "flex items-start gap-2 rounded-md border border-danger-border bg-danger-bg px-3 py-2 text-sm leading-sm text-danger-text",
} as const

/** The page heading on the start screens and the editor. */
export const heading = "text-lg leading-lg font-semibold tracking-snug text-text"
