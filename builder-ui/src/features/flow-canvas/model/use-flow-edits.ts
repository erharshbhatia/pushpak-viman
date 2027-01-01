/**
 * The flow canvas's edit layer: canvas gestures, keys and drawer actions
 * turned into document edits (`entities/flow/model/flow-edits.ts`) handed to the page's `commit`
 * (the draft session's `edit`, with undo). It keeps only what the questions in between need
 * (which way out, replace or add a condition, what happens next) and the clipboard.
 *
 * Positions follow one rule: as long as the author has placed nothing, the canvas lays the flow
 * out by itself. The first time a step is placed by hand (moved, dropped, pasted, added as the
 * next step) the whole drawing is kept as it is on screen (every drawn step's position is
 * stored), so a later edit never reflows what the author arranged. "Tidy up" forgets them all.
 *
 * Stages are edited here too: rename, merge, split, "Move to stage…", re-suggest, and a
 * step dropped inside another stage's frame moves to that stage (with its move, one undo step).
 * They are written to `layout.stages` only (`features/flow-canvas/model/flow-stages.ts`).
 * Stored positions are always those of the flow with every stage open: in a closed-up view
 * (stages collapsed in the automatic layout) a placement is mapped back to the open drawing
 * before it is stored.
 */
import { useCallback, useMemo, useState } from "react"

import type { Point, BuilderCatalog, Forms, ConnectChoice as Choice, Stage } from "@/entities/flow"
import {
  CONVERSATION_END,
  conversationEndConfig,
  isConversationEnd,
  addNextNode,
  addNode,
  clearFlowPositions,
  connectExit,
  exitTarget,
  removeExits,
  retargetExits,
  type FlowCopy,
  specNodes,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import type { Ask, DoubleAsk, From } from "./asks"
import type { CanvasEditing, ConnectDrop } from "./drawn-elements"
import { NEW_EXIT_HANDLE } from "./drawn-elements"
import { exitChoices, hasExits } from "./exit-choices"
import type { FlowModel } from "./flow-model"
import { moveToStageIn } from "./flow-stages"
import type { Laid } from "./layout"
import { NEW_STEP_SIZE } from "./positions"
import { isStageCard, stageAtDrop, type FlowFrame } from "./stage-frames"
import { useBranchCopy, type FreeExits } from "./use-branch-copy"
import { useClipboard } from "./use-clipboard"
import { useDrawerEdits } from "./use-drawer-edits"
import { usePlacement } from "./use-placement"
import { useStageEdits } from "./use-stage-edits"

/** What the page gives the canvas to edit with (absent on read-only pages). */
export interface FlowEditing {
  catalog: BuilderCatalog
  forms: Forms
  /** Store the next document (the draft session's `edit`; one undo step). */
  commit: (next: FlowCopy) => void
  undo: () => void
  redo: () => void
  canUndo: boolean
  canRedo: boolean
  /** Delete these steps; the page asks how to reconnect when other steps lead to one. */
  requestDelete: (stepIds: readonly string[]) => void
  /** Steps whose ways out a deletion left leading nowhere: step id → exits. */
  broken: ReadonlyMap<string, readonly string[]>
}

export interface FlowEditsInput {
  editing: FlowEditing | null
  spec: JsonObject
  layout: JsonObject | null
  model: FlowModel | null
  laid: Laid | null
  /** The middle of the view in flow coordinates (for keyboard adds). */
  centre: () => Point
  selected: string | null
  select: (stepId: string | null) => void
  picked: ReadonlySet<string>
  pickedLine: string | null
  clearPicks: () => void
  /** Lay out and Fit again after a tidy up. */
  refit: () => void
  /** The flow's stages as shown, with their frames (null: no stages). */
  stages: {
    shown: readonly Stage[]
    frames: readonly FlowFrame[]
    byStep: ReadonlyMap<string, string>
  } | null
  /** The open drawing behind a closed-up view (stages collapsed in the automatic layout). */
  expanded: Laid | null
}

export interface StageEdits {
  rename: (stageId: string, title: string) => void
  merge: (stageId: string) => void
  /** "Start a new stage at": `atStep` (and what follows it on the canvas) becomes a new stage. */
  split: (stageId: string, atStep: string) => void
  moveTo: (stepIds: readonly string[], stageId: string) => void
  resuggest: () => void
  /** Whether the author has saved stages (else the canvas shows the suggestion). */
  saved: boolean
}

/** What answering a question does, from the edit layer. */
export interface QuestionActions {
  spec: JsonObject
  catalog: BuilderCatalog
  nameOf: (id: string) => string
  setAsk: (ask: Ask | null) => void
  chooseExit: (input: ChooseExitInput) => void
  startBranch: (step: string, at: Point) => void
  freeExits: (step: string) => FreeExits | null
  copyBranch: (step: string, to: { source: string; label: string } | null) => void
  /** "Replace" or "Add a condition" chosen for a way out that already leads somewhere. */
  answerDouble: (ask: DoubleAsk, choice: Choice) => void
  createAt: (input: CreateAtInput) => void
  endConversation: (input: EndConversationInput) => void
}

export interface FlowQuestionProps {
  ask: Ask
  actions: QuestionActions
}

/** The edit layer's handlers for the canvas, the drawer and the open question. */
export interface FlowEdits {
  canvas: CanvasEditing | null
  /** The question open on the canvas, for `ui/FlowQuestion.tsx` (null: none). */
  question: FlowQuestionProps | null
  /** Close an open question; false when none was open (Escape then closes the drawer). */
  closeDialog: () => boolean
  tidyUp: () => void
  copy: () => boolean
  paste: () => void
  duplicate: () => void
  /** "Duplicate this branch" for the step picked (the toolbar's button). */
  duplicateBranch: () => void
  deleteSelection: () => void
  addType: (type: string) => void
  drawer: DrawerEdits | null
  stages: StageEdits | null
}

/** What the side column can change. */
export interface DrawerEdits {
  makeStart: (stepId: string) => void
  isStart: (stepId: string) => boolean
  /**
   * "Move to stage…": the stages to choose from, and the step's own; null without
   * stages.
   */
  stage:
    | ((stepId: string) => { current: string | null; options: { id: string; title: string }[] })
    | null
  moveToStage: (input: { stepId: string; stageId: string }) => void
}

interface LandInput {
  base: FlowCopy
  from: From
  target: string
  choice: Choice
}

export interface CreateAtInput {
  type: string
  flow: Point
  from: From | null
  choice: Choice
  title?: string
}

export interface EndConversationInput {
  flow: Point
  from: From
  choice: Choice
}

export interface ChooseExitInput {
  source: string
  label: string
  onto: string | null
  flow: Point
  at: Point
}

/** The canvas's edit layer: gestures, keys and drawer actions turned into document edits. */
export function useFlowEdits(input: FlowEditsInput): FlowEdits {
  const { editing, spec, layout, model, laid, centre, refit, clearPicks } = input
  const { picked, selected, pickedLine, stages: stagesIn } = input
  const [ask, setAsk] = useState<Ask | null>(null)
  const copy = useMemo<FlowCopy>(() => ({ spec, layout }), [spec, layout])
  const nameOf = useCallback((id: string) => model?.names.get(id) ?? "a step", [model])

  const expanded = input.expanded
  const placement = usePlacement({ spec, layout, copy, model, laid, expanded })
  const { pinned, stepOf, lineExits, spotNear } = placement

  const commit = editing?.commit
  const select = input.select

  /** Finish a new line: `from` connected (or moved) to `target`. */
  const land = useCallback(({ base, from, target, choice }: LandInput): JsonObject => {
    if ("line" in from)
      return retargetExits({ spec: base.spec, source: from.source, edgeIds: from.line, to: target })

    return connectExit({ spec: base.spec, source: from.source, label: from.label, target, choice })
  }, [])

  const createAt = useCallback(
    ({ type, flow, from, choice, title }: CreateAtInput) => {
      if (!commit) return

      const at = spotNear({ x: flow.x - NEW_STEP_SIZE.width / 2, y: flow.y - 32 })
      const base = pinned()
      const made =
        from && !("line" in from)
          ? addNextNode({ copy: base, node: { type, at, title }, from: { ...from, choice } })
          : addNode(base, { type, at, title })
      const next =
        from && "line" in from
          ? { ...made.copy, spec: land({ base: made.copy, from, target: made.id, choice }) }
          : made.copy

      commit(next)
      select(made.id)
    },
    [commit, spotNear, pinned, land, select],
  )

  /** The shared "Conversation ended" ending: found, or made at `flow`. */
  const endConversation = useCallback(
    ({ flow, from, choice }: EndConversationInput) => {
      if (!commit) return

      const existing = specNodes(spec).find(({ id, type, stored }) =>
        isConversationEnd({ id, type, config: stored }),
      )?.id

      if (existing) {
        commit({ spec: land({ base: copy, from, target: existing, choice }), layout })

        return
      }

      const at = spotNear({ x: flow.x - NEW_STEP_SIZE.width / 2, y: flow.y - 32 })
      const made = addNode(pinned(), {
        type: "COMPLETE",
        at,
        id: CONVERSATION_END,
        config: conversationEndConfig(),
      })

      commit({ ...made.copy, spec: land({ base: made.copy, from, target: made.id, choice }) })
    },
    [commit, spec, copy, layout, spotNear, pinned, land],
  )

  /** A way out chosen: connect to `onto`, or ask what comes next; a used one asks first. */
  const chooseExit = useCallback(
    ({ source, label, onto, flow, at }: ChooseExitInput) => {
      if (!commit) return

      const current = exitTarget({ spec, source, label })

      if (current !== null && (onto === null || current !== onto)) {
        setAsk({ kind: "double", at, source, label, onto, flow })

        return
      }

      if (onto === null) {
        setAsk({ kind: "next", at, flow, from: { source, label }, choice: "replace" })

        return
      }

      setAsk(null)

      if (current !== onto)
        commit({ spec: connectExit({ spec, source, label, target: onto }), layout })
    },
    [commit, spec, layout],
  )

  const onConnectDrop = useCallback(
    (drop: ConnectDrop) => {
      if (!commit) return

      const source = stepOf(drop.from)

      if (!source) return

      // A collapsed stage's card is not a step: open the stage to connect into it.
      if (drop.onto && isStageCard(drop.onto)) return

      const onto = drop.onto ? stepOf(drop.onto) : null

      if (drop.handle !== NEW_EXIT_HANDLE) {
        const line = lineExits(drop.handle)

        if (line.length === 0) return

        if (onto) commit({ spec: retargetExits({ spec, source, edgeIds: line, to: onto }), layout })
        else
          setAsk({
            kind: "next",
            at: drop.screen,
            flow: drop.flow,
            from: { source, line },
            choice: "replace",
          })

        return
      }

      if (!editing) return

      const choices = exitChoices({ spec, stepId: source, catalog: editing.catalog })

      if (choices.length === 1)
        chooseExit({
          source,
          label: defined(choices[0], "choices[0]").label,
          onto,
          flow: drop.flow,
          at: drop.screen,
        })
      else setAsk({ kind: "exit", at: drop.screen, source, onto, flow: drop.flow })
    },
    [commit, editing, spec, layout, stepOf, lineExits, chooseExit],
  )

  const canvas = useMemo<CanvasEditing | null>(() => {
    if (!editing || !commit) return null

    return {
      onMoved: (positions) => {
        const placed = pinned(positions)
        // One step dropped inside another stage's frame joins that stage (same undo step).
        const stages = stagesIn
        const [only] = positions.size === 1 ? [...positions] : []
        const box = only ? laid?.nodes.get(only[0]) : undefined
        const into =
          stages && only && box
            ? stageAtDrop({
                frames: stages.frames,
                box: { x: only[1].x, y: only[1].y, width: box.w, height: box.h },
                own: stages.byStep.get(only[0]) ?? null,
              })
            : null

        commit(
          stages && only && into
            ? moveToStageIn({
                copy: placed,
                shown: stages.shown,
                stepIds: [only[0]],
                stageId: into,
              })
            : placed,
        )
      },
      onConnectDrop,
      onNodeMenu: (stepId, at) => setAsk({ kind: "menu", at, step: stepId }),
      onDropType: ({ type, flow }) => createAt({ type, flow, from: null, choice: "replace" }),
      broken: editing.broken,
      canExit: (stepId) => hasExits({ spec, stepId, catalog: editing.catalog }),
    }
  }, [editing, commit, pinned, onConnectDrop, spec, createAt, stagesIn, laid])

  const closeDialog = useCallback(() => {
    if (!ask) return false

    setAsk(null)

    return true
  }, [ask])

  const tidyUp = useCallback(() => {
    if (!commit) return

    commit({ spec, layout: clearFlowPositions(layout) })
    refit()
  }, [commit, spec, layout, refit])

  /** The step a copy or delete acts on: the one picked, else the one the drawer shows. */
  const actedOn = useCallback((): string[] => {
    const steps = [...picked].flatMap((id) => stepOf(id) ?? [])

    if (steps.length) return [...new Set(steps)]

    return selected ? [selected] : []
  }, [picked, selected, stepOf])

  const { copyStep, paste, duplicate } = useClipboard({
    editing,
    copy,
    model,
    laid,
    centre,
    placement,
    actedOn,
    select,
    clearPicks,
  })
  const { copyBranch, freeExits, startBranch, duplicateBranchOfPicked } = useBranchCopy({
    editing,
    spec,
    laid,
    expanded,
    placement,
    nameOf,
    actedOn,
    select,
    clearPicks,
    setAsk,
  })

  const deleteSelection = useCallback(() => {
    if (!editing || !commit) return

    if (pickedLine) {
      const line = model?.edges.find((e) => e.id === pickedLine)
      const source = line ? stepOf(line.source) : null

      if (line && source)
        commit({ spec: removeExits({ spec, source, edgeIds: line.stepEdges }), layout })

      clearPicks()

      return
    }

    const steps = actedOn()

    if (steps.length) editing.requestDelete(steps)
  }, [editing, commit, pickedLine, clearPicks, model, stepOf, spec, layout, actedOn])

  const addType = useCallback(
    (type: string) => {
      const c = centre()

      createAt({ type, flow: { x: c.x, y: c.y }, from: null, choice: "replace" })
    },
    [createAt, centre],
  )

  const drawer = useDrawerEdits({ editing, spec, layout, copy, stages: stagesIn })
  const stageEdits = useStageEdits({ editing, layout, copy, laid, stages: stagesIn, refit })

  /** "Replace" or "Add a condition" for a way out that already leads somewhere. */
  const answerDouble = (double: DoubleAsk, choice: Choice) => {
    if (double.onto === null) {
      setAsk({
        kind: "next",
        at: double.at,
        flow: double.flow,
        from: { source: double.source, label: double.label },
        choice,
      })

      return
    }

    setAsk(null)
    commit?.({
      spec: connectExit({
        spec,
        source: double.source,
        label: double.label,
        target: double.onto,
        choice,
      }),
      layout,
    })

    // A condition still has to be written: the drawer opens on the step that chooses.
    if (choice === "condition") select(double.source)
  }
  const question: FlowQuestionProps | null =
    ask && editing
      ? {
          ask,
          actions: {
            spec,
            catalog: editing.catalog,
            nameOf,
            setAsk,
            chooseExit,
            startBranch,
            freeExits,
            copyBranch,
            answerDouble,
            createAt,
            endConversation,
          },
        }
      : null

  return {
    canvas,
    question,
    closeDialog,
    tidyUp,
    copy: copyStep,
    paste,
    duplicate,
    duplicateBranch: duplicateBranchOfPicked,
    deleteSelection,
    addType,
    drawer,
    stages: stageEdits,
  }
}
