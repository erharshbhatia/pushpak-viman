/**
 * What the draft's side column adds to the node editor panel: the canvas's own facts
 * about the open step (its summary, the tags on its ways out, who leads here, the start, the
 * stage), so the column is ONE panel instead of a read-out stacked over it. Composed by
 * `features/flow-canvas/ui/side-column.ts`; absent where the panel stands alone (the old
 * canvas).
 */
import { createContext, useContext, type ReactNode } from "react"

/** A tag on a way out: it is a failure exit, it loops back, or the canvas does not draw it. */
export type ExitTag = "failure" | "loop" | "not drawn"

/** A step that leads to the open one, by the words of its way out. */
interface ReachedFrom {
  stepId: string
  name: string
  words: string
}

/** Whether the open step is the start, and how to make it so. */
interface StartAction {
  isStart: boolean
  make: () => void
}

/** A stage the open step can move to. */
interface StageOption {
  id: string
  title: string
}

/** The open step's stage, the stages it can move to, and the move. */
interface StageMove {
  current: string
  options: readonly StageOption[]
  move: (stageId: string) => void
}

/** The canvas's facts about the open step, composed into the node editor panel. */
export interface SideExtras {
  icon: ReactNode
  /** The kind's colour class (flow.css `.g-*`), as the canvas draws the step. */
  tone: string
  /** One plain-words line: what the step does. */
  summary: string
  /** Further plain-words notes under the summary. */
  notes: readonly string[]
  /** The kind line's suffix: "on the main path", "ending". */
  badges: readonly string[]
  /** Tags on the ways out, by exit label. */
  tags: ReadonlyMap<string, readonly ExitTag[]>
  reachedFrom: readonly ReachedFrom[]
  onSelect: (stepId: string) => void
  /** "Make this the start": null on a step that cannot be the start (an ending). */
  start: StartAction | null
  stage: StageMove | null
}

/** Each tag's pill. */
const TAG_LOOK = {
  failure:
    "flex h-4.5 items-center rounded-full border border-danger-border bg-danger-bg px-1.5 text-[10px] font-semibold text-danger-text",
  loop: "flex h-4.5 items-center rounded-full border border-primary-border bg-primary-subtle px-1.5 text-[10px] font-semibold text-primary",
  "not drawn":
    "flex h-4.5 items-center rounded-full border border-border bg-subtle px-1.5 text-[10px] font-semibold text-text-secondary",
} as const satisfies Record<ExitTag, string>

const NONE: ReadonlyMap<string, readonly ExitTag[]> = new Map()
const TagsContext = createContext<ReadonlyMap<string, readonly ExitTag[]>>(NONE)

/** Gives the panel's way-out rows the open step's tags, by exit label. */
export const ExitTagsProvider = TagsContext.Provider

/** The tags on one way out of the open step. */
export function ExitTags({ label }: { label: string }) {
  const tags = useContext(TagsContext).get(label) ?? []

  if (tags.length === 0) return null

  return (
    <span className="exit-tags flex items-center gap-1" data-testid={`exit-tags-${label}`}>
      {tags.map((t) => (
        <span key={t} className={TAG_LOOK[t]}>
          {t === "loop" ? "↺ loop" : t}
        </span>
      ))}
    </span>
  )
}
