/**
 * Tells the page what a new arrangement shows: its stages, and each step's ways out.
 */
import { useEffect } from "react"

import type { Stage } from "@/entities/flow"
import { useLatest } from "@/shared/hooks/use-latest"

import type { Arranged } from "./arrange"
import type { ExitInfo } from "./flow-model"

/** Per step, its ways out as drawn (loop, failure, folded away), the main path and the endings. */
export interface StepFacts {
  exits: ReadonlyMap<string, readonly ExitInfo[]>
  spine: readonly string[]
  endings: ReadonlySet<string>
}

interface UseArrangedReportsInput {
  arranged: Arranged | null
  shownStages: readonly Stage[]
  onStages: ((stages: readonly Stage[]) => void) | undefined
  onStepFacts: ((facts: StepFacts) => void) | undefined
}

/** Reports the stages shown and the step facts once a flow is drawn. */
export function useArrangedReports({
  arranged,
  shownStages,
  onStages,
  onStepFacts,
}: UseArrangedReportsInput): void {
  const stagesSeen = useLatest(onStages)

  useEffect(() => {
    if (arranged) stagesSeen.current?.(shownStages)
  }, [arranged, shownStages, stagesSeen])

  const factsSeen = useLatest(onStepFacts)

  useEffect(() => {
    if (arranged)
      factsSeen.current?.({
        exits: arranged.model.exits,
        spine: arranged.model.spine,
        endings: arranged.model.endings,
      })
  }, [arranged, factsSeen])
}
