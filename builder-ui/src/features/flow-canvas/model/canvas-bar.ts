/**
 * What each part of the flow canvas's bar shows and does (`ui/bar/CanvasBar.tsx` draws it): views,
 * search, editing, stages, problems, display and zoom. The canvas's hooks build these parts.
 */
import type { KeyboardEvent, RefObject } from "react"

import type { CanvasViews } from "./use-canvas-views"

/** "Rows by stage" (or rows fitting the screen) or one line. */
export type BarLayout = "auto" | "line"

export interface BarSearch {
  ref: RefObject<HTMLInputElement | null>
  query: string
  onQuery: (query: string) => void
  onKeyDown: (event: KeyboardEvent<HTMLInputElement>) => void
  /** "2 of 5", or null with nothing typed. */
  count: string | null
}

/** The two duplicate actions offered while a step is selected. */
interface BarDuplicate {
  step: () => void
  branch: () => void
}

export interface BarEditing {
  canUndo: boolean
  canRedo: boolean
  undo: () => void
  redo: () => void
  /** Steps were placed by hand, so Tidy up has something to do. */
  canTidy: boolean
  tidy: () => void
  /** A step (or several) is selected: the two duplicate actions. */
  duplicate: BarDuplicate | null
}

/** "Re-suggest stages", and whether there is anything to forget. */
interface BarResuggest {
  enabled: boolean
  run: () => void
}

/** The Stages menu: "Collapse all", "Expand all" and, while editing, "Re-suggest stages". */
export interface BarStages {
  /** Every stage is collapsed already. */
  allCollapsed: boolean
  /** No stage is collapsed. */
  allOpen: boolean
  collapseAll: () => void
  expandAll: () => void
  /** Editing: forget the stages as changed and suggest them again. */
  resuggest: BarResuggest | null
}

/** The development-only "Layout numbers" switch. */
interface BarNumbers {
  on: boolean
  set: (on: boolean) => void
}

/** The Display menu: show all exits, the layout and layout numbers. */
export interface BarDisplay {
  showAll: boolean
  setShowAll: (on: boolean) => void
  layout: BarLayout
  setLayout: (layout: BarLayout) => void
  /** Steps are placed by hand: the layout is fixed until Tidy up. */
  layoutFixed: boolean
  /** The flow has stages: the automatic layout is rows by stage. */
  byStage: boolean
  /** Development only: the layout's numbers drawn on the canvas. */
  numbers: BarNumbers | null
}

export interface BarZoom {
  percent: number
  fit: () => void
  zoomIn: () => void
  zoomOut: () => void
  actualSize: () => void
}

/** The problems button: its words, its tooltip and what a click opens. */
interface BarProblems {
  words: string
  title: string
  onClick: () => void
}

/** Each part of the bar; a null part is left out. */
export interface CanvasBarProps {
  views: CanvasViews | null
  search: BarSearch
  editing: BarEditing | null
  /** Null when the flow has no stages to collapse. */
  stages: BarStages | null
  problems: BarProblems | null
  display: BarDisplay
  zoom: BarZoom
}
