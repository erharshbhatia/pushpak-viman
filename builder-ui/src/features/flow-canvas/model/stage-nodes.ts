/**
 * What the stage nodes on the flow canvas carry (`ui/StageNodes.tsx` draws them): a frame round an
 * expanded stage, a collapsed stage's card and a stage view tile, with the path mark and the
 * stage actions each one offers.
 */
import type { Placed } from "./layout"
import type { FlowFrame, StageTile } from "./stage-frames"

/** How a shown path marks a drawn stage, step or line: on it, dimmed beside it, or no path. */
export type StageMark = "run" | "dim" | "none"

/** What the stage layer can do; edits are absent where the canvas only reads. */
export interface StageActions {
  collapse: (stageId: string, collapsed: boolean) => void
  openTile: (tile: StageTile) => void
  rename?: ((stageId: string, title: string) => void) | undefined
  merge?: ((stageId: string) => void) | undefined
  split?: ((stageId: string, atStep: string) => void) | undefined
}

/** A step a new stage can start at. */
interface SplitPoint {
  id: string
  name: string
}

/** One drawn frame of an expanded stage, with what its name bar shows and offers. */
export interface FrameView {
  frame: FlowFrame
  title: string
  steps: number
  problems: number
  /** The next stage's name ("Merge with …"), or null for the last stage. */
  next: string | null
  /** The steps a new stage can start at (all but the first, in drawn order). */
  splitAt: SplitPoint[]
  mark: StageMark
}

export interface FrameData extends Record<string, unknown> {
  view: FrameView
  actions: StageActions
}

/** What a collapsed stage's card carries: its laid-out node, problems, mark and actions. */
export interface CardData extends Record<string, unknown> {
  placed: Placed
  problems: number
  mark: StageMark
  actions: StageActions
}

/** What a stage view tile carries: the tile, the zoom its text is sized for, mark and actions. */
export interface TileData extends Record<string, unknown> {
  tile: StageTile
  zoom: number
  mark: StageMark
  actions: StageActions
}
