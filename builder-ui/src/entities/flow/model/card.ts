/**
 * Story card geometry, made for the old canvas's node template and auto-layout (`canvas-edits.ts`
 * still takes a new card's size from it):
 * a header (the name and a small kind badge), a body (the message, answer buttons and plain
 * lines, pre-wrapped here so drawing and layout agree on the height), and the exits: chips along
 * the bottom, or, for a decision list (a switch BRANCH, or many exits), one row per exit with its
 * port on the right. Ports sit exactly where the template draws its handles.
 */
import type { Story, StoryLineKind } from "./story"
import { firstChars, wrap } from "./words"

/** The narrowest a full card is drawn, in pixels. */
export const CARD_MIN_WIDTH = 240
/** Height of a full card's header (name and kind badge). */
export const CARD_HEADER = 28
/** Height of one line of a full card's story. */
export const CARD_LINE = 15
/** Padding above and below a full card's body. */
const CARD_PAD = 6

/** Height of one button drawn on a full card. */
export const BUTTON_HEIGHT = 20
/** Height of an exit chip under a full card. */
const CARD_CHIP_HEIGHT = 30
/** Height of one exit row when a full card draws its exits as rows. */
const CARD_ROW_HEIGHT = 22
/** Space under a full card that has no exits. */
const CARD_SINK_FOOTER = 6
/** Above this many exits, or this total chip width, exits are drawn as rows. */
const MAX_CHIPS = 4
const MAX_CHIPS_WIDTH = 460
const CHAR = 6.1
const SMALL_CHAR = 5.4
const CHIP_PAD = 16
const CHIP_GAP = 6
const SIDE = 8
const MESSAGE_LINES = 3

/** One line an exit draws when it has several (a guarded list: "If …", "Otherwise"). */
export interface ExitBranch {
  edgeId: string
  /** The branch in words ("If Lock › Status is “Locked”", "Otherwise"). */
  text: string
  /** Where it goes when drawn as a chip ("→ Hand to a person"). */
  note?: string | undefined
}

/** One exit as the card draws it (ordered, worded). */
export interface ExitInput {
  /** The edge label: the handle id and the document key. */
  label: string
  /** The exit in plain words. */
  text: string
  /** Where a stubbed edge goes: "↺ back to Wait for update", "→ Finish: resolved". */
  note?: string | undefined
  required: boolean
  common: boolean
  /** No edge leaves from it. */
  open: boolean
  /** It should have an edge and has none (a switch value with no target, a lost edge). */
  missing?: boolean
  /** A compact card gives each line of a guarded list its own port. */
  branches?: readonly ExitBranch[] | undefined
}

/** One exit of a card: where its chip or row sits and where its line leaves. */
export interface CardExit extends ExitInput {
  side: "bottom" | "right"
  /** Box of the chip or row, relative to the card. */
  x: number
  y: number
  width: number
  height: number
  /** The port (handle centre on the card's edge). */
  port: { x: number; y: number }
}

/** One line of text on a card, at its height from the top. */
export interface CardLine {
  kind: StoryLineKind | "message" | "condition"
  text: string
  y: number
}

/** One button drawn on a card, with its box. */
interface CardButton {
  text: string
  x: number
  y: number
  width: number
}

/** Where one drawn line leaves a compact card: its own port on the bottom edge. */
interface CardPort {
  edgeId: string
  label: string
  text: string
  note?: string | undefined
  /** The port's slot (its label sits in it, under the card), relative to the card. */
  x: number
  width: number
  /** The port itself: the bottom of the slot. */
  port: { x: number; y: number }
}

/** Where everything on a card goes: its size, lines, buttons and exits. */
export interface CardGeometry {
  width: number
  height: number
  lines: CardLine[]
  buttons: CardButton[]
  exits: CardExit[]
  mode: "chips" | "rows" | "compact"
  /** A compact card's one line: what it says or does. */
  summary?: string
  /** A compact card's ports for the lines of a guarded list, by edge id. */
  ports?: readonly CardPort[]
}

function chipWidth(e: ExitInput): number {
  return Math.ceil(Math.max(e.text.length * CHAR, (e.note?.length ?? 0) * SMALL_CHAR) + CHIP_PAD)
}

interface CardGeometryInput {
  story: Pick<Story, "message" | "buttons" | "lines" | "cases">
  exits: readonly ExitInput[]
  conditions?: readonly string[]
  forceRows?: boolean
}

/** The card for `story` with `exits` (already ordered); `conditions` are a guarded BRANCH's rows. */
export function cardGeometry({
  story,
  exits,
  conditions = [],
  forceRows = false,
}: CardGeometryInput): CardGeometry {
  const chipWidths = exits.map(chipWidth)
  const chipsTotal =
    chipWidths.reduce((a, w) => a + w, 0) + CHIP_GAP * Math.max(0, exits.length - 1) + 2 * SIDE
  const rows =
    forceRows || story.cases !== null || exits.length > MAX_CHIPS || chipsTotal > MAX_CHIPS_WIDTH
  const rowsWidth = rows
    ? Math.max(
        ...exits.map(
          (e) =>
            Math.ceil((e.text.length + (e.note ? e.note.length * 0.9 + 3 : 0)) * CHAR) +
            2 * SIDE +
            12,
        ),
        0,
      )
    : 0
  const width = Math.ceil(Math.max(CARD_MIN_WIDTH, rows ? Math.min(rowsWidth, 380) : chipsTotal))
  const perLine = Math.max(16, Math.floor((width - 2 * SIDE - 8) / CHAR))

  const lines: CardLine[] = []
  let y = CARD_HEADER + CARD_PAD

  if (story.message) {
    for (const text of wrap({ text: `“${story.message}”`, perLine, maxLines: MESSAGE_LINES })) {
      lines.push({ kind: "message", text, y })
      y += CARD_LINE
    }
  }

  const buttons: CardButton[] = []

  if (story.buttons.length) {
    let x = SIDE

    if (lines.length) y += 3

    for (const label of story.buttons) {
      const text = firstChars(label, 22)
      const w = Math.ceil(text.length * SMALL_CHAR + 14)

      if (x + w > width - SIDE && x > SIDE) {
        x = SIDE
        y += BUTTON_HEIGHT + 4
      }

      buttons.push({ text, x, y, width: w })
      x += w + 4
    }

    y += BUTTON_HEIGHT + 3
  }

  for (const l of story.lines) {
    for (const text of wrap({ text: l.text, perLine, maxLines: l.kind === "action" ? 2 : 1 })) {
      lines.push({ kind: l.kind, text, y })
      y += CARD_LINE
    }
  }

  for (const c of conditions) {
    lines.push({ kind: "condition", text: firstChars(c, perLine), y })
    y += CARD_LINE
  }

  const bodyEnd = y + (y > CARD_HEADER + CARD_PAD ? CARD_PAD - 2 : -CARD_PAD + 2)

  const placed: CardExit[] = []
  let height: number

  if (exits.length === 0) {
    height = bodyEnd + CARD_SINK_FOOTER
  } else if (rows) {
    let rowY = bodyEnd + 2

    for (const e of exits) {
      placed.push({
        ...e,
        side: "right",
        x: 0,
        y: rowY,
        width,
        height: CARD_ROW_HEIGHT,
        port: { x: width, y: rowY + CARD_ROW_HEIGHT / 2 },
      })
      rowY += CARD_ROW_HEIGHT
    }

    height = rowY + 4
  } else {
    const top = bodyEnd
    let x = (width - chipsTotal) / 2 + SIDE

    exits.forEach((e, i) => {
      const w = chipWidths[i] ?? 0

      placed.push({
        ...e,
        side: "bottom",
        x,
        y: top,
        width: w,
        height: CARD_CHIP_HEIGHT,
        port: { x: x + w / 2, y: top + CARD_CHIP_HEIGHT },
      })
      x += w + CHIP_GAP
    })
    height = top + CARD_CHIP_HEIGHT
  }

  return {
    width,
    height: Math.ceil(height),
    lines,
    buttons,
    exits: placed,
    mode: rows ? "rows" : "chips",
  }
}

/*
 * Compact cards: every card the same size, so a layout is predictable and stays put
 * when a step is renamed or its message changes. A card is its name with a small kind badge and
 * one line of what it says or does; under it, one small label per way out (its port at the
 * bottom), and under that the chip of a line not drawn ("→ Hand to a person"). The full story
 * (messages, buttons, conditions, what it saves) is in the hover card and the side panel.
 * A step with more than three ports is two or three widths wide, on the same grid.
 */
/** One grid width: the width of a compact card with up to three ports, in pixels. */
export const COMPACT_WIDTH = 280
/** The gap a wide card spans, so wide cards line up with the grid of narrow ones. */
const COMPACT_GRID_GAP = 60

/** The card itself: header and one line. */
export const COMPACT_BODY = 50
/** The port labels under the card: the way out, then its chip. */
export const COMPACT_STRIP = 28
/** Height of a compact card: the card itself, then its port labels. */
export const COMPACT_HEIGHT = COMPACT_BODY + COMPACT_STRIP
const PORTS_PER_WIDTH = 3
const MAX_WIDTHS = 3

/** The width of a compact card with `ports` ports (one, two or three grid widths). */
export function compactWidth(ports: number): number {
  const widths = Math.min(MAX_WIDTHS, Math.max(1, Math.ceil(ports / PORTS_PER_WIDTH)))

  return widths * COMPACT_WIDTH + (widths - 1) * COMPACT_GRID_GAP
}

/** What a compact card says in one line: the message, else the first line of what it does. */
function summaryOf(story: Pick<Story, "message" | "buttons" | "lines" | "kind">): string {
  if (story.message) return `“${story.message}”`

  const line = story.lines[0]?.text

  if (line) return line

  if (story.buttons.length) return story.buttons.join(" · ")

  return ""
}

/** The compact card for `story` with `exits` (already ordered). */
export function compactGeometry(
  story: Pick<Story, "message" | "buttons" | "lines" | "kind">,
  exits: readonly ExitInput[],
): CardGeometry {
  const slots = exits.reduce((n, e) => n + Math.max(1, e.branches?.length ?? 0), 0)
  const width = compactWidth(slots)
  const slot = slots ? width / slots : width
  const placed: CardExit[] = []
  const ports: CardPort[] = []
  let at = 0

  for (const e of exits) {
    const count = Math.max(1, e.branches?.length ?? 0)
    const x = at * slot

    placed.push({
      ...e,
      side: "bottom",
      x,
      y: COMPACT_BODY,
      width: count * slot,
      height: COMPACT_STRIP,
      port: { x: x + (count * slot) / 2, y: COMPACT_HEIGHT },
    })
    ;(e.branches ?? []).forEach((b, i) => {
      const left = x + i * slot

      ports.push({
        edgeId: b.edgeId,
        label: e.label,
        text: b.text,
        note: b.note,
        x: left,
        width: slot,
        port: { x: left + slot / 2, y: COMPACT_HEIGHT },
      })
    })
    at += count
  }

  return {
    width,
    height: COMPACT_HEIGHT,
    lines: [],
    buttons: [],
    exits: placed,
    mode: "compact",
    summary: summaryOf(story),
    ports,
  }
}
