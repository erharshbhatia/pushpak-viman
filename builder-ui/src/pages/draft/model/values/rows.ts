/** The height of an auto-growing text box. Pure: no React. */

/** Rows for an auto-growing box: one per 48 characters or line, up to 8. */
export function rowsFor(text: string): number {
  const lines = text
    .split("\n")
    .reduce((n, line) => n + Math.max(1, Math.ceil(line.length / 48)), 0)

  return Math.min(8, Math.max(1, lines))
}
