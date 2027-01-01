/**
 * The change note of a version ("what changed", asked at "Go live").
 * The engine stores it: `PublishRequest.note` (1–500 characters) is kept on the version and in
 * the `PUBLISHED` event, and comes back as `VersionSummaryOut.note`. Pure.
 */

/** The longest note the engine takes. */
export const NOTE_MAX = 500

/**
 * A note ready to send: trimmed and cut to `NOTE_MAX`, null when empty (the engine refuses an
 * empty note).
 */
export function noteToSend(note: string | null | undefined): string | null {
  const trimmed = (note ?? "").trim()

  return trimmed ? trimmed.slice(0, NOTE_MAX) : null
}

/** The note a version was published with, or null. */
export function noteOf(summary: { note?: string | null }): string | null {
  return noteToSend(summary.note)
}
