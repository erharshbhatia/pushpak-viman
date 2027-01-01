/**
 * State kept in `localStorage` under `key`, read once on mount. The codec owns the encoding: `read`
 * turns what is stored (null when nothing is, or storage is blocked) into the value, and `write`
 * turns a value into what to store (null removes the key). Setting a value stores it, then sets
 * the state. With `writeOnMount` the value read is stored back after the first commit (a value
 * made up on read, such as a fresh id, is then the one kept). Blocked storage is ignored: the
 * value holds for this page.
 */
import { useCallback, useEffect, useRef, useState } from "react"

export interface StorageCodec<T> {
  read(raw: string | null): T
  write(value: T): string | null
}

function readItem(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

interface WriteItemInput {
  key: string
  raw: string | null
}

function writeItem({ key, raw }: WriteItemInput): void {
  try {
    if (raw === null) window.localStorage.removeItem(key)
    else window.localStorage.setItem(key, raw)
  } catch {
    // Storage blocked (private window): the value holds for this page.
  }
}

export function useStoredState<T>({
  key,
  codec,
  writeOnMount = false,
}: {
  key: string
  codec: StorageCodec<T>
  writeOnMount?: boolean
}): [T, (next: T) => void] {
  const [value, setValue] = useState(() => codec.read(readItem(key)))
  const initial = useRef(value)

  useEffect(() => {
    if (writeOnMount) writeItem({ key, raw: codec.write(initial.current) })
  }, [key, codec, writeOnMount])

  const set = useCallback(
    (next: T) => {
      writeItem({ key, raw: codec.write(next) })
      setValue(next)
    },
    [key, codec],
  )

  return [value, set]
}
