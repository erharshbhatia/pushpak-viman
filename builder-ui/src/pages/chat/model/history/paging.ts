/**
 * Paging through the conversations. The engine pages by position ("after this chat"), so the page
 * keeps where each page reached so far starts. Other filters start again at page 1.
 */
import { PAGE_SIZE } from "./filters"

export interface PageView {
  /** The filters these pages belong to. */
  key: string
  /** Where pages 2, 3, … up to the shown one start. Page 1 needs none. */
  starts: readonly string[]
}

/** The view for the filters `key`: the one held, or page 1 when it belongs to other filters. */
export function viewFor(view: PageView, key: string): PageView {
  return view.key === key ? view : { key, starts: [] }
}

export function nextPage(view: PageView, nextCursor: string): PageView {
  return { ...view, starts: [...view.starts, nextCursor] }
}

export function previousPage(view: PageView): PageView {
  return { ...view, starts: view.starts.slice(0, -1) }
}

export function cursorOf(view: PageView): string | null {
  return view.starts.at(-1) ?? null
}

interface RangeInput {
  view: PageView
  shown: number
  total: number
}

/** `26–50 of 80`, or `1 chat` / `12 chats` when one page holds them all. */
export function rangeWords({ view, shown, total }: RangeInput): string {
  if (view.starts.length === 0 && shown >= total)
    return `${total} ${total === 1 ? "chat" : "chats"}`

  const first = view.starts.length * PAGE_SIZE + 1

  return `${first}–${first + shown - 1} of ${total}`
}
