/**
 * Step search (Ctrl/⌘ F): the steps whose words hold the query; Enter (or ↓) shows the
 * next, ↑ the one before, Escape clears it.
 */
import { useMemo, useState, type RefObject } from "react"

import type { StoryVocabulary } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import type { Arranged } from "./arrange"
import type { BarSearch } from "./canvas-bar"
import { findSteps, searchCount, stepMatch } from "./search"
import type { BringIntoViewInput } from "./use-show-step"

/** The bar's search box, and the steps it matches (lit on the canvas). */
export interface CanvasSearch {
  search: BarSearch
  matchSet: ReadonlySet<string>
}

interface UseCanvasSearchInput {
  spec: JsonObject
  vocabulary: StoryVocabulary
  arranged: Arranged | null
  searchRef: RefObject<HTMLInputElement | null>
  bringIntoView: (input: BringIntoViewInput) => void
}

/** The search box's state and keys; a match is shown with `bringIntoView`. */
export function useCanvasSearch({
  spec,
  vocabulary,
  arranged,
  searchRef,
  bringIntoView,
}: UseCanvasSearchInput): CanvasSearch {
  const [query, setQuery] = useState("")
  const [found, setFound] = useState(-1)
  const matches = useMemo(
    () => findSteps({ spec, vocabulary, query, names: arranged?.model.names }),
    [spec, vocabulary, query, arranged],
  )
  const matchSet = useMemo<ReadonlySet<string>>(() => new Set(matches), [matches])
  const showMatch = (step: 1 | -1) => {
    const i = stepMatch({ count: matches.length, current: found, step })

    if (i < 0) return

    setFound(i)
    bringIntoView({ asked: defined(matches[i], "matches[i]"), pan: true })
  }

  const search: BarSearch = {
    ref: searchRef,
    query,
    onQuery: (next) => {
      setQuery(next)
      setFound(-1)
    },
    onKeyDown: (e) => {
      if (e.key === "Enter" || e.key === "ArrowDown") {
        e.preventDefault()
        showMatch(e.shiftKey ? -1 : 1)
      } else if (e.key === "ArrowUp") {
        e.preventDefault()
        showMatch(-1)
      } else if (e.key === "Escape") {
        e.preventDefault()
        setQuery("")
        setFound(-1)
      }
    },
    count: query.trim() !== "" ? searchCount({ count: matches.length, current: found }) : null,
  }

  return { search, matchSet }
}
