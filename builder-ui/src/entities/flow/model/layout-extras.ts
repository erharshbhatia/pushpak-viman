import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import type { Stage } from "./stages"

/** A sticky note on the canvas: its text and where it sits. */
export interface StickyNote {
  id: string
  text: string
  x: number
  y: number
}

/** A named frame around steps, which the author can collapse to hide them. */
export interface Section {
  id: string
  title: string
  x: number
  y: number
  width: number
  height: number
  collapsed: boolean
  /** Nodes inside the section (what collapsing hides). */
  nodes: string[]
}

/** The review aids a draft's layout carries: notes, sections and the author's stages. */
export interface LayoutExtras {
  notes: StickyNote[]
  sections: Section[]
  /**
   * The author's stages, `layout.stages: [{id, title, nodes}]`; absent until the
   * author changes one (the canvas shows the suggestion until then).
   */
  stages?: Stage[] | undefined
}

/** A layout with no review aids. */
export const NO_EXTRAS: LayoutExtras = { notes: [], sections: [] }

const num = (v: JsonValue | undefined, fallback = 0) =>
  typeof v === "number" && Number.isFinite(v) ? v : fallback
const str = (v: JsonValue | undefined) => (typeof v === "string" ? v : "")
const objectsOf = (v: JsonValue | undefined) => (Array.isArray(v) ? v.map(asObject) : [])
const stringsOf = (v: JsonValue | undefined) =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []

/** The review aids stored in `layout`; entries without an id are left out. */
export function readExtras(layout: JsonObject | null | undefined): LayoutExtras {
  if (!layout) return NO_EXTRAS

  const notes = objectsOf(layout.notes).flatMap((n): StickyNote[] =>
    str(n.id) ? [{ id: str(n.id), text: str(n.text), x: num(n.x), y: num(n.y) }] : [],
  )
  const sections = objectsOf(layout.sections).flatMap((s): Section[] => {
    if (!str(s.id)) return []

    return [
      {
        id: str(s.id),
        title: str(s.title) || "Section",
        x: num(s.x),
        y: num(s.y),
        width: num(s.width, 400),
        height: num(s.height, 300),
        collapsed: s.collapsed === true,
        nodes: stringsOf(s.nodes),
      },
    ]
  })
  const stages = objectsOf(layout.stages).flatMap((s): Stage[] =>
    str(s.id) ? [{ id: str(s.id), title: str(s.title) || "Stage", nodes: stringsOf(s.nodes) }] : [],
  )
  const extras: LayoutExtras = { notes, sections }

  if (stages.length) extras.stages = stages

  return extras
}

/** A drawn node's box, for framing nodes in a section. */
export interface Box {
  id: string
  x: number
  y: number
  width: number
  height: number
}
