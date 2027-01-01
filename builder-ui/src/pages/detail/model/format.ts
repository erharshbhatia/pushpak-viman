/** A timestamp from the API (ISO 8601) in the viewer's locale; the raw text if it does not parse. */
export function formatTime(iso: string): string {
  const date = new Date(iso)

  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString()
}
