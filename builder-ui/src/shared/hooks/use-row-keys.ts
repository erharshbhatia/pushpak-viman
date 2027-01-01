import { useState } from "react"

let rowSeq = 0
const freshKeys = (n: number): number[] => Array.from({ length: n }, () => ++rowSeq)

/** Row keys for a list of `length` rows; the edit handlers keep them in step with the list. */
export interface RowKeys {
  keys: number[]
  /** `count` rows were appended (each call adds to the last, so calls in a loop add up). */
  added: (count?: number) => void
  /** A row was inserted at `index` (a duplicate goes right after its source). */
  inserted: (index: number) => void
  removed: (index: number) => void
  moved: (index: number, delta: -1 | 1) => void
  /** The list was replaced from outside (e.g. Revert): every row starts afresh. */
  reset: () => void
}

/**
 * Stable keys for the rows of a list the user edits row by row, so a row keeps its own state when
 * one above it is added, moved or removed. A list that changed length some other way (revert,
 * undo, reload) gets fresh keys. For a list edited from outside, use `useItemKeys`; for a
 * read-only list, `textKeys`.
 */
export function useRowKeys(length: number): RowKeys {
  const [keys, setKeys] = useState(() => freshKeys(length))
  const current = keys.length === length ? keys : freshKeys(length)

  if (current !== keys) setKeys(current)

  return {
    keys: current,
    added: (count = 1) => setKeys((last) => [...last, ...freshKeys(count)]),
    inserted: (index) => setKeys((last) => last.toSpliced(index, 0, ...freshKeys(1))),
    removed: (index) => setKeys((last) => last.filter((_, i) => i !== index)),
    moved: (index, delta) => setKeys((last) => swapped({ keys: last, a: index, b: index + delta })),
    reset: () => setKeys(freshKeys(length)),
  }
}

interface SwappedInput {
  keys: number[]
  a: number
  b: number
}

/** `keys` with the entries at `a` and `b` swapped; unchanged when either is out of range. */
function swapped({ keys, a, b }: SwappedInput): number[] {
  const first = keys[a]
  const second = keys[b]

  if (first === undefined || second === undefined) return keys

  return keys.with(a, second).with(b, first)
}
