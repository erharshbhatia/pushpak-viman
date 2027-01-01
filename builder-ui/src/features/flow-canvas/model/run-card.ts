/**
 * What the run card shows (`ui/RunCard.tsx` draws it): the step it is for, where that step is on
 * screen, the run's report and the card's actions. `model/use-run.ts` decides which card is shown.
 */
import type { RunMark, RunVisit } from "@/entities/flow"
import type { PreviewTraversal } from "@/shared/api/builder/dto"

/** A step's box on screen. */
export interface Anchor {
  left: number
  top: number
  right: number
  bottom: number
}

/** The step a card is for: its name, its run mark, its box on screen, and whether it is pinned. */
export interface RunCardTarget {
  name: string
  mark: RunMark
  anchor: Anchor
  pinned: boolean
}

/** The step, the run's report, the replay's limit, and the card's actions. */
export interface RunCardContent {
  target: RunCardTarget
  report: PreviewTraversal
  /** A replay shows only the visits up to this one. */
  until: number | null
  /** How a visit left its step, in words ("Yes → Restart the instance"); null when it did not. */
  leftBy: (visit: RunVisit) => string | null
  onClose: () => void
  /** Open the step's own details (the drawer or the editor); left out, it has none here. */
  onOpenStep?: (() => void) | undefined
}

/** The card shown now: its content, and a key that draws a new card for another step. */
export interface ShownRunCard {
  key: string
  content: RunCardContent
}
