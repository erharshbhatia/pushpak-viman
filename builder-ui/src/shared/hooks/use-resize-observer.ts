/**
 * Calls `onResize` with the element in `ref` at once (in a layout effect, before the first paint)
 * and again `debounceMs` after it stops changing size. The element is read on mount only; the
 * callback is read when it runs (the latest one, as of the last commit).
 */
import { useLayoutEffect, type RefObject } from "react"

import { useLatest } from "./use-latest"

interface UseResizeObserverInput<E extends Element> {
  ref: RefObject<E | null>
  onResize: (element: E) => void
  debounceMs: number
}

export function useResizeObserver<E extends Element>({
  ref,
  onResize,
  debounceMs,
}: UseResizeObserverInput<E>): void {
  const latest = useLatest(onResize)

  useLayoutEffect(() => {
    const element = ref.current

    if (!element) return undefined

    const read = () => latest.current(element)

    read()
    let timer: ReturnType<typeof setTimeout> | undefined
    const observer = new ResizeObserver(() => {
      clearTimeout(timer)
      timer = setTimeout(read, debounceMs)
    })

    observer.observe(element)

    return () => {
      clearTimeout(timer)
      observer.disconnect()
    }
  }, [ref, debounceMs, latest])
}
