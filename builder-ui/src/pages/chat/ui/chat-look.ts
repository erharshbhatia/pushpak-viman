/**
 * The test chat's look, shared by its panels: cards, notes in their
 * tones, the "Engineering details" fold, fact lists and small text. Controls come from the
 * component library (`@/shared/ui`), never from here.
 */

/** A card: the frame each panel sits in. */
export const card = "rounded-lg border border-border bg-surface"

export const cardTitle = "text-sm leading-[18px] font-semibold text-text"

/** The tones a note comes in. */
type NoteTone = "info" | "success" | "warning" | "danger"

/** A one-line note in a tone (what a test chat reaches, a warning, a refusal, a success). */
export const note = {
  info: "block rounded-md border border-primary-border bg-primary-subtle px-3 py-2 text-sm leading-sm text-gray-700",
  success:
    "block rounded-md border border-success-border bg-success-bg px-3 py-2 text-sm leading-sm text-success-text",
  warning:
    "block rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-sm leading-sm text-warning-text",
  danger:
    "block rounded-md border border-danger-border bg-danger-bg px-3 py-2 text-sm leading-sm text-danger-text",
} as const satisfies Record<NoteTone, string>

export const muted = "text-text-tertiary"

export const small = "text-xs leading-xs text-text-tertiary"

/** The `<summary>` of an "Engineering details" or "Details for developers" fold. */
export const foldSummary =
  "w-fit cursor-pointer text-xs leading-xs text-text-tertiary hover:text-text-secondary"

/** A name/value list (engineering facts). */
export const facts =
  "grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs leading-xs [&_dd]:m-0 [&_dd]:break-words [&_dt]:text-text-tertiary"

/** An id or a value in mono. */
export const code = "font-mono text-xs text-text"

export const link = "font-medium text-primary hover:underline"

export const error = "text-sm leading-sm text-danger-text"
