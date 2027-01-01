/**
 * The last validation's findings (in `highlight`, the draft): counted in the toolbar in
 * the verdict's words; a click shows the next step with findings.
 */
import { useMemo, useState } from "react"

import { highlightTally, tallyWords, type CanvasHighlight } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

import type { Arranged } from "./arrange"
import type { CanvasBarProps } from "./canvas-bar"
import { findingSteps } from "./marks"
import type { BringIntoViewInput } from "./use-show-step"

interface UseProblemCycleInput {
  highlight: CanvasHighlight | null
  arranged: Arranged | null
  bringIntoView: (input: BringIntoViewInput) => void
}

/**
 * The toolbar's findings button (null: nothing to fix), cycling through the steps with
 * findings.
 */
export function useProblemCycle({
  highlight,
  arranged,
  bringIntoView,
}: UseProblemCycleInput): CanvasBarProps["problems"] {
  const problemWords = highlight ? tallyWords(highlightTally(highlight)) : ""
  const problemSteps = useMemo(
    () => findingSteps(highlight, arranged ? [...arranged.model.names.keys()] : []),
    [highlight, arranged],
  )
  const [problemAt, setProblemAt] = useState(-1)
  const showProblem = () => {
    if (problemSteps.length === 0) return

    const i = (problemAt + 1) % problemSteps.length

    setProblemAt(i)
    bringIntoView({ asked: defined(problemSteps[i], "problemSteps[i]"), pan: true })
  }

  if (!problemWords) return null

  return {
    words: problemWords,
    onClick: showProblem,
    title: problemSteps.length
      ? "Show the next step with something to fix"
      : "About the workflow as a whole",
  }
}
