/**
 * What the canvas asks the author between a gesture and its edit: which way out, replace or add a
 * condition, what happens next, the step menu, where a copied branch hangs, or a short note.
 */
import type { Point, ConnectChoice } from "@/entities/flow"

/** Where an edit's new line comes from: a step's exit, or a drawn line being moved. */
export type From = { source: string; label: string } | { source: string; line: string[] }

/** "Replace or add a condition?": a way out that already leads somewhere was sent elsewhere. */
export interface DoubleAsk {
  kind: "double"
  at: Point
  source: string
  label: string
  onto: string | null
  flow: Point
}

/** One open question, at the screen point it was asked from (`flow`: where in the drawing). */
export type Ask =
  | { kind: "exit"; at: Point; source: string; onto: string | null; flow: Point }
  | DoubleAsk
  | { kind: "next"; at: Point; flow: Point; from: From; choice: ConnectChoice }
  | { kind: "menu"; at: Point; step: string }
  | { kind: "branch"; at: Point; step: string; source: string }
  | { kind: "note"; at: Point; text: string }
