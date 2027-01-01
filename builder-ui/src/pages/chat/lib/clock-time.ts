/** A message's time of day (`14:05:09`) in the reader's locale, or the text as given when it is not a date. */
export function time(iso: string): string {
  const date = new Date(iso)

  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })
}
