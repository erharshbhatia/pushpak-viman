/**
 * Stable React keys for a list of immutable JSON-like objects that is edited from outside the
 * list (the condition builder's rows): an item keeps its key while it is the same object, and an
 * item edited in place takes over the key of the one it replaced, so a row's local state follows
 * the row when rows above it are removed.
 */
import { useState } from "react"

import { defined } from "@/shared/lib/defined"
import { canonical } from "@/shared/lib/json"

let itemSeq = 0

interface KeyedItems {
  items: readonly object[]
  keys: string[]
}

/**
 * The keys of `items`, carried over from the last list. A list rebuilt with the same contents
 * (`asRoot(null)` makes a new one every render) keeps its keys without another render.
 */
export function useItemKeys(items: readonly object[]): string[] {
  const [last, setLast] = useState<KeyedItems>(() => ({ items, keys: items.map(freshKey) }))

  if (last.items === items || canonical(last.items) === canonical(items)) return last.keys

  const keys = carriedKeys(last, items)

  setLast({ items, keys })

  return keys
}

function freshKey(): string {
  itemSeq += 1

  return `item-${itemSeq}`
}

/**
 * Each item keeps the key of the same object in `last`. An item that is new takes the key of the
 * old item right after its neighbour's (the one it replaced), when no other item kept it.
 */
function carriedKeys(last: KeyedItems, items: readonly object[]): string[] {
  const oldIndex = new Map<object, number>()

  for (const [index, item] of last.items.entries()) {
    if (!oldIndex.has(item)) oldIndex.set(item, index)
  }

  const taken = new Set<number>()
  const kept = items.map((item) => {
    const index = oldIndex.get(item)

    if (index === undefined || taken.has(index)) return undefined

    taken.add(index)

    return index
  })
  const keys: string[] = []
  let previous = -1

  for (const keptIndex of kept) {
    const candidate = previous + 1
    const source =
      keptIndex ?? (candidate < last.keys.length && !taken.has(candidate) ? candidate : undefined)

    if (source === undefined) {
      keys.push(freshKey())
      previous = Number.POSITIVE_INFINITY
      continue
    }

    taken.add(source)
    keys.push(defined(last.keys[source], "last.keys[source]"))
    previous = source
  }

  return keys
}
