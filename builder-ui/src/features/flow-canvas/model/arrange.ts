/**
 * Model + layout + metrics in one call.
 *
 * - A flow with stages (two or more) is laid out by stage: each stage is a row (a long one
 *   wraps over several, so many steps a row, the best Fit wins), and the rows flow like lines of
 *   text (`layout.ts`), so the frames are the rows and never overlap.
 * - Without stages, with rows 'auto', the main path is cut into 1..10 rows and the arrangement
 *   with the best Fit zoom on the canvas wins (fewer jumps and crossings break ties), so the
 *   canvas fits the screen like a page of text. The canvas is the one measured on the page
 *   (`canvas`: the version and diff pages have a side panel), else a 1600×1000 window.
 * - Steps placed by hand (`placed`): one pass, by stage when there are stages, else one row; the
 *   stored positions then win (`positions.ts`).
 * - Collapsed stages are drawn as one card each (`stage-frames.ts collapseModel`). Collapsing is a
 *   view: in the automatic layout the flow closes up round the cards, and `expanded` is the same
 *   flow with every stage open, the positions a hand placement stores (never the closed-up ones).
 */

import type { Stage, StoryVocabulary } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { buildModel, type FlowModel } from "./flow-model"
import { layoutModel, type Laid } from "./layout"
import { CANVAS, measure, type CanvasSize, type Metrics } from "./metrics"
import { collapseModel, showsStages } from "./stage-frames"

/** How the flow is cut into rows: searched (`auto`), one band per stage, or a fixed count. */
export type RowsChoice = "auto" | "stages" | number

/** A flow arranged: its model, its drawing, the drawing's metrics and how it was cut. */
export interface Arranged {
  model: FlowModel
  laid: Laid
  metrics: Metrics
  rows: number
  /** The flow has two or more stages (frames, collapse). */
  staged: boolean
  /** With stages collapsed in the automatic layout: the same flow with every stage open. */
  expanded: Laid | null
}

/** What to arrange for: hidden exits shown or not, the rows, the stages and the canvas. */
export interface ArrangeOptions {
  showAll: boolean
  rows: RowsChoice
  /** The author's saved stages (`layout.stages`). */
  saved?: readonly Stage[] | null
  /** Stages drawn as one card. */
  collapsed?: ReadonlySet<string>
  /** Steps are placed by hand: one pass, no row search. */
  placed?: boolean
  /** The room the flow is fitted into (the measured canvas); a 1600×1000 window when left out. */
  canvas?: CanvasSize
}

// Past 90% everything is legible: then fewer rows (a straighter main path) win.
const score = (m: Metrics) =>
  Math.min(0.9, m.fitZoom) -
  0.08 * m.spineCrossings -
  0.002 * m.crossings -
  0.05 * Math.min(1, m.overlaps)

const NONE: ReadonlySet<string> = new Set()
/** How many steps a row of a stage may hold before the stage wraps (tried in turn). */
const STAGE_ROW_STEPS = [Infinity, 30, 24, 20, 16, 12, 8]

/** One arrangement to try: the rows, and for stages the most steps a row holds. */
interface RowTry {
  rows: number | "stages"
  rowSteps?: number
}

/**
 * The arrangements to try. With stages: one band per stage, a long stage wrapped at so many steps
 * a row (best Fit wins).
 */
function triesFor(staged: boolean, options: ArrangeOptions): RowTry[] {
  if (staged) {
    if (options.placed) return [{ rows: "stages", rowSteps: Infinity }]

    if (options.rows === "auto") {
      return STAGE_ROW_STEPS.map((rowSteps) => ({ rows: "stages", rowSteps }))
    }

    return [{ rows: options.rows }]
  }

  if (options.placed) return [{ rows: 1 }]

  if (options.rows === "auto") return [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((rows) => ({ rows }))

  return [{ rows: options.rows }]
}

interface ArrangeInput {
  spec: JsonObject
  vocabulary: StoryVocabulary
  options: ArrangeOptions
}

/** Model, layout and metrics in one call: the arrangement with the best score wins. */
export async function arrange({ spec, vocabulary, options }: ArrangeInput): Promise<Arranged> {
  const saved = options.saved ?? null
  const collapsed = options.collapsed ?? NONE
  const canvas = options.canvas ?? CANVAS
  const probe = buildModel({
    spec,
    vocabulary,
    options: { showAll: options.showAll, rows: 1, saved },
  })
  const staged = showsStages(probe.flowStages)

  let best: (Omit<Arranged, "expanded"> & { tried: RowTry }) | null = null

  for (const tried of triesFor(staged, options)) {
    const full =
      tried.rows === 1
        ? probe
        : buildModel({
            spec,
            vocabulary,
            options: {
              showAll: options.showAll,
              rows: tried.rows,
              rowSteps: tried.rowSteps,
              saved,
            },
          })
    const model = collapseModel(full, collapsed)
    const laid = await layoutModel(model, canvas)
    const metrics = measure({ model, laid, canvas })
    const candidate = { model, laid, metrics, rows: full.stages.length, staged, tried }

    if (!best || score(metrics) > score(best.metrics) + 1e-6) best = candidate
  }

  const { tried, ...chosen } = defined(best, "best")
  // Collapsed in the automatic layout: the same arrangement with every stage open.
  const closedUp = chosen.model.nodes.some((n) => n.kind === "stage")
  let expanded: Laid | null = null

  if (closedUp && !options.placed) {
    const open = buildModel({
      spec,
      vocabulary,
      options: {
        showAll: options.showAll,
        rows: tried.rows,
        rowSteps: tried.rowSteps,
        saved,
      },
    })

    expanded = await layoutModel(open, canvas)
  }

  return { ...chosen, expanded }
}
