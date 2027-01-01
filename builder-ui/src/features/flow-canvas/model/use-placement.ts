/**
 * Where an edit puts things: a point mapped back to the open drawing, the drawing pinned
 * as it is now, the step a drawn node or line stands for, and a free spot for a new step.
 */
import { useCallback } from "react"

import type { Point } from "@/entities/flow"
import { flowPositions, moveNodes, type FlowCopy, hasNode } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import type { FlowModel } from "./flow-model"
import type { Laid } from "./layout"
import { drawnPositions, freeSpotNear, openPosition } from "./positions"

export interface PlacementInput {
  spec: JsonObject
  layout: JsonObject | null
  copy: FlowCopy
  model: FlowModel | null
  laid: Laid | null
  /** The open drawing behind a closed-up view (stages collapsed in the automatic layout). */
  expanded: Laid | null
}

/** The placing helpers every edit uses. */
export interface Placement {
  /** A point in the drawing as stored (mapped back to the open drawing in a closed-up view). */
  toStored: (at: Point, stepId?: string) => Point
  /** The drawing pinned as it is now (open), plus `extra`: what every hand placement stores. */
  pinned: (extra?: ReadonlyMap<string, Point>) => FlowCopy
  /** The step a drawn node stands for (null: not a step). */
  stepOf: (canvasId: string) => string | null
  /** The step edges a drawn line carries. */
  lineExits: (lineId: string) => string[]
  /**
   * A spot for a new step (stored coordinates): `at` if free, else the nearest free one below
   * it.
   */
  spotNear: (at: Point) => Point
}

/** The placing helpers, kept stable while the drawing and the document stay the same. */
export function usePlacement(input: PlacementInput): Placement {
  const { spec, layout, copy, model, laid, expanded } = input
  /**
   * A point in the drawing as stored: in a closed-up view, moved by the offset (open − shown) of
   * `stepId`, else of the nearest shown step; elsewhere the point itself.
   */
  const toStored = useCallback(
    (at: Point, stepId?: string): Point =>
      expanded && laid ? openPosition({ open: expanded, shown: laid, at, stepId }) : at,
    [expanded, laid],
  )

  const pinned = useCallback(
    (extra: ReadonlyMap<string, Point> = new Map()): FlowCopy => {
      const open = expanded ?? laid
      const now = open ? drawnPositions(open) : new Map<string, Point>()
      const stored = flowPositions(layout)
      const missing = new Map([...now].filter(([id]) => !stored.has(id) && hasNode(spec, id)))
      const moved = new Map([...extra].map(([id, p]) => [id, toStored(p, id)] as const))

      return moveNodes(copy, new Map([...missing, ...moved]))
    },
    [expanded, laid, layout, spec, copy, toStored],
  )

  const stepOf = useCallback(
    (canvasId: string) => laid?.nodes.get(canvasId)?.node.stepId ?? null,
    [laid],
  )
  const lineExits = useCallback(
    (lineId: string) => model?.edges.find((e) => e.id === lineId)?.stepEdges ?? [],
    [model],
  )

  const spotNear = useCallback(
    (at: Point) =>
      toStored(
        laid ? freeSpotNear({ laid, at, size: undefined, pending: flowPositions(layout) }) : at,
      ),
    [laid, layout, toStored],
  )

  return { toStored, pinned, stepOf, lineExits, spotNear }
}
