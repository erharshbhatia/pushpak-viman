/**
 * The palette: the kinds of step, by friendly
 * group, to drag onto the canvas. Each step is one row with its kind's icon and colour, the same
 * as the canvas legend. Enter or a click on an item adds it in the middle of the view, so a step
 * can be added without a mouse. Steps still in preview (no executor in this engine release)
 * show only when asked for.
 */
import { DotsSixVerticalIcon } from "@phosphor-icons/react"
import { useId, type DragEvent } from "react"

import type { BuilderCatalog } from "@/entities/flow"
import { useStoredState, type StorageCodec } from "@/shared/hooks/use-stored-state"
import { cn } from "@/shared/lib/cn"
import { Switch } from "@/shared/ui/switch"

import { typeGroups } from "../model/exit-choices"
import { groupOf } from "../model/flow-model"
import { PALETTE_MIME } from "./Canvas"
import { Icon, iconKey } from "./icons"

const PREVIEW_KEY = "builder.showPreviewTypes"

/** "1" shows them; anything else (or blocked storage) hides them. */
const PREVIEW_CODEC: StorageCodec<boolean> = {
  read: (raw) => raw === "1",
  write: (on) => (on ? "1" : "0"),
}

/** Starts dragging a kind of step onto the canvas. */
function startDrag(event: DragEvent<HTMLButtonElement>, type: string) {
  event.dataTransfer.setData(PALETTE_MIME, type)
  event.dataTransfer.effectAllowed = "copy"
}

/** The kind's colours (flow.css `.g-*`), as the canvas draws a step of this type. */
function colourOf(type: string): string {
  return type === "FAIL" ? "fail" : groupOf(type)
}

/** The catalog to list, and what adding a kind of step (Enter or a click) does. */
interface PaletteProps {
  catalog: BuilderCatalog
  onAdd: (type: string) => void
}

/** The kinds of step by group, to drag onto the canvas or add with Enter or a click. */
export function Palette({ catalog, onAdd }: PaletteProps) {
  const previewId = useId()
  const [preview, setPreview] = useStoredState({ key: PREVIEW_KEY, codec: PREVIEW_CODEC })
  const groups = typeGroups(catalog, preview)
  const hasPreview = catalog.nodeTypes.some((t) => !t.runnable)

  return (
    <nav
      // The canvas SDK sets every element's font from this variable; the palette uses the
      // console's.
      className="flex w-60 flex-none flex-col border-r border-border bg-surface font-sans text-text [--wb-font-family:var(--font-sans)]"
      aria-label="Steps to add"
      data-testid="flow-palette"
    >
      <div className="flex flex-col gap-0.5 px-3.5 pt-3.5 pb-1.5">
        <div className="text-sm leading-[18px] font-semibold">Add a step</div>
        <div className="text-xs leading-xs text-text-tertiary">
          Drag onto the canvas, or press Enter.
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-y-auto px-2 pt-1.5 pb-3">
        {groups.map(([group, items]) => (
          <div key={group} className="flex flex-col gap-px">
            <div className="px-1.5 pt-1 pb-0.5 text-[11px] leading-[14px] font-semibold tracking-[0.05em] text-text-tertiary uppercase">
              {group}
            </div>
            {items.map((item) => (
              <button
                key={item.type}
                type="button"
                draggable
                className="flow-palette-item group/item flex w-full cursor-grab items-start gap-2.25 rounded-md border-0 bg-transparent px-1.5 py-1.25 text-left text-[13px] leading-[18px] text-text outline-none hover:bg-subtle focus-visible:bg-subtle focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary active:cursor-grabbing"
                data-testid={`palette-${item.type}`}
                title={item.tip}
                onDragStart={(e) => startDrag(e, item.type)}
                onClick={() => onAdd(item.type)}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    `g-${colourOf(item.type)}`,
                    "grid size-5.5 shrink-0 place-items-center rounded-[5px] border-[1.2px] border-(--accent) bg-(--soft) text-(--accent)",
                  )}
                >
                  <Icon
                    name={iconKey({ type: item.type, group: groupOf(item.type), kind: "step" })}
                    size={14}
                  />
                </span>
                <span className="min-w-0 flex-1 pt-0.5">{item.title}</span>
                <DotsSixVerticalIcon
                  aria-hidden="true"
                  weight="bold"
                  className="size-3 shrink-0 self-center text-text-tertiary opacity-0 group-hover/item:opacity-100 group-focus-visible/item:opacity-100"
                />
              </button>
            ))}
          </div>
        ))}
      </div>
      {hasPreview && (
        <div className="flex items-center justify-between gap-2 border-t border-border px-3.5 py-2.5">
          <label
            htmlFor={previewId}
            className="cursor-pointer text-xs leading-xs text-text-secondary"
          >
            Show steps still in preview
          </label>
          <Switch id={previewId} checked={preview} onCheckedChange={setPreview} />
        </div>
      )}
    </nav>
  )
}
