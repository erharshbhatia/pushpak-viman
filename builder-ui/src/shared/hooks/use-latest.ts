/**
 * The latest value as a ref, for a callback or an effect that reads it when it runs without
 * depending on it. The ref is set after each commit (an effect with no dependencies), so code
 * that runs while rendering still reads the value of the last commit, and effects declared after
 * the call read the new one.
 */
import { useEffect, useRef, type RefObject } from "react"

export function useLatest<T>(value: T): RefObject<T> {
  const ref = useRef(value)

  useEffect(() => {
    ref.current = value
  })

  return ref
}
