/**
 * The path view and the outline view as one hook, for any page with a canvas: the
 * draft's Canvas tab and the read-only version viewer.
 * The page passes the views to the canvas, which shows them in its bar (`ui/bar/CanvasBar.tsx`),
 * renders `ViewOverlays` over it, and passes `highlight(h)` to the canvas. Esc clears a shown path. A test's path is read by
 * `run-path.ts scenarioPath`: from the steps it names, else walked from its script (approximate).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import {
  withPath,
  type CanvasHighlight,
  useLastRuns,
  specNodeNames,
  exitsOf,
  extendRoute,
  pathFromVisits,
  pathMarks,
  routeStart,
  type PathStep,
  ownVisits,
  type RunView,
  suggestionPath,
  useNodeVocabulary,
  specNode,
} from "@/entities/flow"
import type { StepExit } from "@/entities/flow"
import type { CoveragePath, Suggestion } from "@/shared/api/builder/dto"
import { useEventListener } from "@/shared/hooks/use-event-listener"
import { useStoredState, type StorageCodec } from "@/shared/hooks/use-stored-state"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { groupByStage, outlineOf, shortStep, type Outline, type OutlineStage } from "./outline"
import { coveragePath, scenarioPath } from "./run-path"

/** Where a shown path came from. */
export type PathSource =
  | { kind: "scenario"; index: number }
  | { kind: "run" }
  | { kind: "route" }
  | { kind: "suggestion" }

/** A path shown on the canvas: where it came from, what it is called, and its steps. */
export interface ShownPath {
  source: PathSource
  /** What the strip calls it: the test's title, "The last test chat", "A route you pick". */
  label: string
  steps: PathStep[]
  /** A test that names no step: its path is walked from its script, an approximation. */
  approximate?: boolean
}

/** A test the path picker offers: its index in the draft's tests, and its title. */
export interface ScenarioChoice {
  index: number
  title: string
}

export type ViewMode = "canvas" | "outline"

/** The path and outline views of a page: what is shown, and the actions that change it. */
export interface CanvasViews {
  mode: ViewMode
  setMode: (mode: ViewMode) => void
  outline: Outline
  path: ShownPath | null
  /** The run the shown path is of, with its values; null for any other path. */
  run: RunView | null
  /** Replaying the run: the step shown last (an index into the path's steps), or null for all. */
  at: number | null
  replay: (at: number | null) => void
  scenarios: ScenarioChoice[]
  hasRun: boolean
  show: (source: PathSource) => void
  clear: () => void
  /** A route being picked: take `exit` from its last step, or undo the last one. */
  take: (exit: StepExit) => void
  back: () => void
  /** The ways out of the last step of a route being picked. */
  routeExits: StepExit[]
  /** A step's short name ("Ask: Which instance…", "Look up: Get health"). */
  stepName: (nodeId: string) => string
  /**
   * Open a step's card on the canvas (back on the canvas when the outline is open); `select`
   * false only brings it into view.
   */
  open: (nodeId: string, select?: boolean) => void
  /** The canvas's marks with the shown path on them. */
  highlight: (base: CanvasHighlight) => CanvasHighlight
  /** The workflow has stages. */
  hasStages: boolean
  /** Whether a shown path opens the stages it passes through (remembered per viewer). */
  openStages: boolean
  setOpenStages: (on: boolean) => void
  coverage: boolean
  setCoverage: (on: boolean) => void
}

export interface CanvasViewsOptions {
  planned?: Suggestion
  plannedPaths?: readonly CoveragePath[]
  spec: JsonObject
  scenarios: readonly JsonValue[]
  /** The key the last test-chat run of this workflow is kept under (`runKey`). */
  runKey: string
  /** Focus a card by node id; `select` false only brings it into view. */
  focus: (nodeId: string, select?: boolean) => void
  /** Canvas id of a node id (a node added since the canvas drew has another one). */
  canvasId?: (nodeId: string) => string
  /** The stages the canvas shows: the outline is grouped by them. */
  stages?: readonly OutlineStage[]
  /** The page was opened on a run (`?run=`): show it once it is read. */
  openRun?: string | null
}

/** The path view and the outline view for a page with a canvas (see the module note). */
export function useCanvasViews({
  spec,
  scenarios,
  runKey,
  focus,
  canvasId,
  stages,
  planned,
  plannedPaths,
  openRun = null,
}: CanvasViewsOptions): CanvasViews {
  const vocabulary = useNodeVocabulary()
  const [mode, setMode] = useState<ViewMode>("canvas")
  const [picked, setPath] = useState<ShownPath | null>(null)
  const [at, replay] = useState<number | null>(null)
  const [seenRun, setSeenRun] = useState<string | null>(null)
  const [coverage, setCoverage] = useState(false)
  const [seenPlan, setSeenPlan] = useState<string | null>(null)
  const planKey = planned ? `${planned.id}:${plannedPaths?.map((p) => p.id).join(",") ?? ""}` : null
  const visits = useLastRuns((s) => s.runs[runKey])
  const recorded = useLastRuns((s) => s.reports[runKey])

  const outline = useMemo(
    () => groupByStage(outlineOf(spec, vocabulary), stages ?? []),
    [spec, vocabulary, stages],
  )
  const [openStages, setOpenStages] = useStoredState({
    key: OPEN_STAGES_KEY,
    codec: OPEN_STAGES_CODEC,
  })
  const exits = useMemo(() => exitsOf(spec, vocabulary), [spec, vocabulary])

  if (planned && planKey !== seenPlan) {
    setSeenPlan(planKey)
    setPath({
      source: { kind: "suggestion" },
      label:
        typeof planned.scenario.title === "string" ? planned.scenario.title : "A suggested test",
      ...coveragePath(suggestionPath(planned, plannedPaths), exits),
    })
  }

  if (openRun !== null && openRun !== seenRun && recorded?.report.traversal.id === openRun) {
    setSeenRun(openRun)
    setPath(RUN_PATH)
  }

  // The run shown is the run as it is now: the chat's next turn goes on lighting it.
  const showsRun = picked?.source.kind === "run"
  const runSteps = useMemo(
    () => (showsRun ? pathFromVisits({ spec, visits: visits ?? [], exits }) : null),
    [showsRun, spec, visits, exits],
  )
  const path = useMemo(
    () => (picked && runSteps ? { ...picked, steps: runSteps } : picked),
    [picked, runSteps],
  )
  const until = runSteps && at !== null ? (runSteps[at]?.seqs?.at(-1) ?? null) : null
  const run = useMemo<RunView | null>(
    () =>
      showsRun && recorded
        ? { report: recorded.report, own: ownVisits(recorded.report, recorded.installedAs), until }
        : null,
    [showsRun, recorded, until],
  )
  const names = useMemo(() => specNodeNames(spec, vocabulary), [spec, vocabulary])
  const stepName = useCallback(
    (nodeId: string) => {
      return shortStep({
        type: specNode(spec, nodeId)?.type ?? "",
        name: names.get(nodeId) ?? "A step",
      })
    },
    [spec, names],
  )
  const choices = useMemo(
    () =>
      scenarios.map((raw, index) => {
        const title = asObject(raw).title

        return {
          index,
          title: typeof title === "string" && title.trim() ? title.trim() : `Test ${index + 1}`,
        }
      }),
    [scenarios],
  )

  const show = useCallback(
    (source: PathSource) => {
      replay(null)

      if (source.kind === "scenario") {
        const { steps, approximate } = scenarioPath({
          spec,
          scenario: scenarios[source.index] ?? {},
          exits,
        })

        setPath({ source, label: choices[source.index]?.title ?? "A test", steps, approximate })
      } else if (source.kind === "run") {
        setPath(RUN_PATH)
      } else {
        setPath({ source, label: "A route you pick", steps: routeStart(spec) })
      }

      setMode("canvas")
    },
    [spec, scenarios, exits, choices],
  )
  const clear = useCallback(() => {
    replay(null)
    setPath(null)
  }, [])
  const take = useCallback(
    (exit: StepExit) =>
      setPath((p) =>
        p && p.source.kind === "route" ? { ...p, steps: extendRoute(p.steps, exit) } : p,
      ),
    [],
  )
  const back = useCallback(
    () =>
      setPath((p) =>
        p && p.source.kind === "route" && p.steps.length > 1
          ? { ...p, steps: p.steps.slice(0, -1) }
          : p,
      ),
    [],
  )

  useEventListener({
    target: "window",
    type: "keydown",
    handler: (event) => {
      // A field or menu that used the key itself (the search box clearing its words, a menu
      // closing) keeps the path: it marks the key as used, or the key was pressed inside a menu.
      const inMenu = event.target instanceof Element && event.target.closest('[role="menu"]')

      if (event.key === "Escape" && !event.defaultPrevented && !inMenu) clear()
    },
    enabled: path !== null,
  })

  const open = useCallback(
    (nodeId: string, select?: boolean) => {
      setMode("canvas")
      // The canvas stays drawn under the outline: focus once the outline has closed.
      window.setTimeout(() => focus(nodeId, select), 0)
    },
    [focus],
  )

  // Opened on a run: start at the step it is at, close enough to read it (zoomed out to the whole
  // workflow the canvas shows stages, not steps).
  const lastStep = runSteps?.at(-1)?.nodeId ?? null
  const landed = useRef<string | null>(null)

  useEffect(() => {
    if (seenRun === null || landed.current === seenRun || lastStep === null) return

    landed.current = seenRun
    open(lastStep, false)
  }, [seenRun, lastStep, open])

  const marks = useMemo(() => {
    if (!path) return null

    const { nodes, edges } = pathMarks(
      at === null || !runSteps ? path.steps : path.steps.slice(0, at + 1),
    )
    const toCanvas = canvasId ?? ((id: string) => id)

    return { nodes: new Set([...nodes].map(toCanvas)), edges }
  }, [path, at, runSteps, canvasId])
  const highlight = useCallback(
    (base: CanvasHighlight) => withPath({ highlight: base, path: marks, run }),
    [marks, run],
  )

  const last = path?.source.kind === "route" ? path.steps[path.steps.length - 1]?.nodeId : undefined
  const routeExits = last ? (exits.get(last) ?? []) : []

  return {
    mode,
    setMode,
    outline,
    path,
    run,
    at: runSteps ? at : null,
    replay,
    scenarios: choices,
    hasRun: (visits?.length ?? 0) > 0,
    show,
    clear,
    take,
    back,
    routeExits,
    stepName,
    open,
    highlight,
    hasStages: (stages ?? []).filter((s) => s.nodes.length > 0).length > 1,
    openStages,
    setOpenStages,
    coverage,
    setCoverage,
  }
}

/** The last test chat's path; its steps are read from the run as it is now. */
const RUN_PATH: ShownPath = { source: { kind: "run" }, label: "The last test chat", steps: [] }

const OPEN_STAGES_KEY = "builder.views.openStagesOnPath"

/** Anything but "0" (nothing stored, or blocked storage) is on. */
const OPEN_STAGES_CODEC: StorageCodec<boolean> = {
  read: (raw) => raw !== "0",
  write: (on) => (on ? "1" : "0"),
}
