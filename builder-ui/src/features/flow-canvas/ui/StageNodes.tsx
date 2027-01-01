/**
 * Stages drawn on the flow canvas, as React Flow nodes in flow coordinates:
 *
 * - a **frame** round each expanded stage, behind its steps: a name bar with a collapse button,
 *   the name (renamed in place), the step count, "N problems inside" and a menu ("Merge with …",
 *   "Start a new stage at …"). Only the bar takes the pointer, so the canvas pans and box-selects
 *   through the frame;
 * - a **stage card** for each collapsed stage: name, step count, problems, a one-line summary and
 *   its ways out; lines leave and enter it like any step's. ▸ or a double-click opens it;
 * - **tiles** in the stage view (zoomed out): one per stage and one for the endings; a click
 *   opens that stage and zooms to it.
 *
 * Read-only canvases (a version, the diff) collapse and open stages and nothing more.
 */
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react"
import { memo, useRef, useState } from "react"

import { defined } from "@/shared/lib/defined"
import { textKeys } from "@/shared/lib/text-keys"

import { FRAME_HEADER } from "../model/layout"
import { CARD_EXITS_SHOWN } from "../model/stage-frames"
import type { CardData, FrameData, StageMark, TileData } from "../model/stage-nodes"

/** A frame, card or tile's `data-path` value. */
type PathAttr = "on" | "off" | undefined

/** A frame, card or tile's `data-path`: on the path, off it, or absent with no path shown. */
const PATH_ATTR = { run: "on", dim: "off", none: undefined } satisfies Record<StageMark, PathAttr>

interface PluralInput {
  n: number
  one: string
  many: string
}

const plural = ({ n, one, many }: PluralInput) => `${n} ${n === 1 ? one : many}`

/** The frame round an expanded stage: its name bar collapses, renames, merges or splits it. */
export const FrameNode = memo(function FrameNode({ data }: NodeProps<Node<FrameData>>) {
  const { view, actions } = data
  const { frame } = view
  const [draft, setDraft] = useState<string | null>(null)
  const cancelled = useRef(false)
  const [menu, setMenu] = useState(false)
  const title = draft ?? view.title
  // A long stage wrapped over rows: the first frame is named and edited, the others continue it.
  const first = frame.part === 0
  const readOnly = !actions.rename || !first
  const commit = () => {
    if (cancelled.current) {
      cancelled.current = false
      setDraft(null)

      return
    }

    if (actions.rename && title.trim() && title.trim() !== view.title)
      actions.rename(frame.stageId, title)

    setDraft(null)
  }

  return (
    <div
      className={`stage-frame${view.mark !== "none" ? ` is-${view.mark}` : ""}`}
      data-testid="stage-frame"
      data-stage={frame.stageId}
      data-part={frame.part}
      data-path={PATH_ATTR[view.mark]}
      style={{ width: frame.width, height: frame.height }}
    >
      <div className="stage-bar nodrag nopan" style={{ height: FRAME_HEADER }}>
        <button
          type="button"
          data-testid="stage-toggle"
          aria-label={`Collapse ${view.title}`}
          title="Collapse this stage into one card"
          onClick={() => actions.collapse(frame.stageId, true)}
        >
          ▾
        </button>
        <input
          aria-label="Stage name"
          data-testid="stage-title"
          value={first ? title : `${title} (continued)`}
          readOnly={readOnly}
          disabled={readOnly}
          size={Math.max(8, Math.min(40, title.length + (first ? 1 : 13)))}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur()

            if (e.key === "Escape") {
              cancelled.current = true
              e.currentTarget.blur()
            }
          }}
        />
        {first && (
          <span className="stage-count" data-testid="stage-count">
            {plural({ n: view.steps, one: "step", many: "steps" })}
          </span>
        )}
        {first && view.problems > 0 && (
          <span className="stage-problems" data-testid="stage-problems">
            {plural({ n: view.problems, one: "problem", many: "problems" })} inside
          </span>
        )}
        {!readOnly && (view.next !== null || view.splitAt.length > 0) && (
          <span className="stage-menu-wrap">
            <button
              type="button"
              data-testid="stage-menu"
              aria-haspopup="menu"
              aria-expanded={menu}
              aria-label={`More for ${view.title}`}
              onClick={() => setMenu(!menu)}
              onKeyDown={(event) => {
                // Escape closes the open menu and does nothing else (the path stays).
                if (event.key !== "Escape" || !menu) return

                event.preventDefault()
                setMenu(false)
              }}
            >
              ⋯
            </button>
            {menu && (
              <div
                className="stage-menu"
                role="menu"
                data-testid="stage-menu-list"
                tabIndex={-1}
                onKeyDown={(event) => {
                  if (event.key !== "Escape") return

                  event.preventDefault()
                  setMenu(false)
                }}
              >
                {view.next !== null && actions.merge && (
                  <button
                    type="button"
                    role="menuitem"
                    data-testid="stage-merge"
                    onClick={() => {
                      setMenu(false)
                      actions.merge?.(frame.stageId)
                    }}
                  >
                    Merge with “{view.next}”
                  </button>
                )}
                {view.splitAt.length > 0 && actions.split && (
                  <label className="stage-split">
                    Start a new stage at
                    <select
                      data-testid="stage-split"
                      value=""
                      onChange={(e) => {
                        setMenu(false)

                        if (e.target.value) actions.split?.(frame.stageId, e.target.value)
                      }}
                    >
                      <option value="">a step…</option>
                      {view.splitAt.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
            )}
          </span>
        )}
      </div>
    </div>
  )
})

/** A collapsed stage as one card: name, steps, problems, summary and ways out. */
export const StageCardNode = memo(function StageCardNode({ data }: NodeProps<Node<CardData>>) {
  const { placed, problems, mark, actions } = data
  const n = placed.node
  const card = defined(n.card, "n.card")
  const shown = card.exits.slice(0, CARD_EXITS_SHOWN)
  const more = card.exits.length - shown.length

  return (
    <div
      className={`fnode k-stage${mark === "run" ? " is-run" : ""}${mark === "dim" ? " is-dim" : ""}`}
      style={{ width: placed.w, height: placed.h }}
      data-testid="stage-card"
      data-stage={card.stageId}
      data-path={PATH_ATTR[mark]}
      title={[
        `${n.name}: ${plural({ n: card.steps.length, one: "step", many: "steps" })}`,
        ...card.exits,
        "Double-click to open.",
      ].join("\n")}
      onDoubleClick={() => actions.collapse(card.stageId, false)}
    >
      <Handle
        type="target"
        position={Position.Left}
        id="in"
        style={{ left: placed.shape.x, top: placed.shape.h / 2 }}
        isConnectable={false}
      />
      <div
        className="stage-card shape"
        style={{ left: placed.shape.x, top: 0, width: placed.shape.w, height: placed.shape.h }}
      >
        <div className="stage-card-header">
          <button
            type="button"
            className="nodrag nopan"
            data-testid="stage-expand"
            aria-label={`Open ${n.name}`}
            title="Open this stage"
            onClick={() => actions.collapse(card.stageId, false)}
          >
            ▸
          </button>
          <strong className="stage-card-title" data-testid="stage-card-title">
            {n.name}
          </strong>
        </div>
        <div className="stage-card-count">
          {plural({ n: card.steps.length, one: "step", many: "steps" })}
          {problems > 0 && (
            <span className="stage-problems" data-testid="stage-problems">
              {" "}
              · {plural({ n: problems, one: "problem", many: "problems" })} inside
            </span>
          )}
        </div>
        <div className="stage-card-summary" data-testid="stage-card-summary">
          {card.summary}
        </div>
        <div className="stage-card-exits" data-testid="stage-card-exits">
          {textKeys(shown, (x) => x).map(([key, x], i) => (
            <span key={key} className="stage-exit">
              <span className="stage-chip">{x}</span>
              {more > 0 && i === shown.length - 1 && (
                <span className="stage-chip more">+{more} more</span>
              )}
            </span>
          ))}
        </div>
      </div>
      {placed.outputs.map((o) => (
        <Handle
          key={o.edgeId}
          type="source"
          position={Position.Right}
          id={o.edgeId}
          style={{ left: placed.shape.x + placed.shape.w, top: o.dy }}
          isConnectable={false}
        />
      ))}
    </div>
  )
})

interface TileFontInput {
  zoom: number
  tile: { width: number; height: number; title: string }
}

/** Screen px of a tile's title; its count is drawn at `COUNT_SHARE` of it. */
const TITLE_PX = 18
const COUNT_SHARE = 13 / 18
const TILE_GAP = 12
/** A tile's padding and border, both sides. */
const TILE_PADDING = 54
/** A bold character's width and a line's height, as shares of the font size. */
const CHAR = 0.62
const LINE = 1.15
const COUNT_LINE = 1.5

/** The title's font size in canvas px: as large as `TITLE_PX` on screen, while it fits the tile. */
function tileFont({ zoom, tile }: TileFontInput): number {
  const wide = tile.width - TILE_PADDING
  const longest = Math.max(...tile.title.split(" ").map((word) => word.length))
  const fits = (font: number) => {
    const lines = Math.ceil((tile.title.length * font * CHAR * 1.1) / wide)

    return (
      longest * font * CHAR <= wide &&
      lines * font * LINE + TILE_GAP + font * COUNT_SHARE * COUNT_LINE <= tile.height - 8
    )
  }
  let font = TITLE_PX / Math.max(zoom, 0.05)

  while (font > 8 && !fits(font)) font *= 0.94

  return Math.max(8, font)
}

/** A stage view tile (zoomed out): a click opens the stage and zooms to it. */
export const TileNode = memo(function TileNode({ data }: NodeProps<Node<TileData>>) {
  const { tile, zoom, mark, actions } = data
  const endings = tile.stageId === null
  const font = tileFont({ zoom, tile })

  return (
    <button
      type="button"
      className={`stage-tile nodrag nopan${endings ? " endings" : ""}`}
      data-testid={endings ? "endings-tile" : "stage-tile"}
      data-stage={tile.stageId ?? undefined}
      data-path={PATH_ATTR[mark]}
      style={{ width: tile.width, height: tile.height }}
      title={endings ? "How the flow ends" : `${tile.title}: open this stage`}
      onClick={() => actions.openTile(tile)}
      disabled={endings}
    >
      <span className="stage-tile-title" style={{ fontSize: font }}>
        {tile.title}
      </span>
      <span className="stage-tile-count" style={{ fontSize: font * COUNT_SHARE }}>
        {tile.count}
      </span>
    </button>
  )
})
