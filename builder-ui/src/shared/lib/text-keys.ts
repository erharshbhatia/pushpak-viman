/**
 * Stable React keys for a list of static items: each item's own text, with `#2`, `#3`… added
 * when the same text repeats. A key another item already has is skipped, so a text that looks
 * numbered ("a#2") cannot clash with a repeat ("a", "a#2", "a" gives "a", "a#2", "a#3").
 */
export function textKeys<T>(items: readonly T[], textOf: (item: T) => string): [string, T][] {
  const seen = new Map<string, number>()
  const used = new Set<string>()
  const keyed: [string, T][] = []

  for (const item of items) {
    const text = textOf(item)
    let count = (seen.get(text) ?? 0) + 1
    let key = count === 1 ? text : `${text}#${count}`

    while (used.has(key)) {
      count += 1
      key = `${text}#${count}`
    }

    seen.set(text, count)
    used.add(key)
    keyed.push([key, item])
  }

  return keyed
}
