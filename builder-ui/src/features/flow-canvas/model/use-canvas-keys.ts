/**
 * The canvas's keys, only while the canvas (not a field elsewhere) has the keyboard: Ctrl/⌘ F goes
 * to the search box; Escape closes a question, then the drawer, then the selection; while editing,
 * Delete/Backspace, Ctrl/⌘ Z, Shift+Ctrl/⌘ Z or Ctrl/⌘ Y, and Ctrl/⌘ C / V / D.
 */
import type { RefObject } from "react"

import { useEventListener } from "@/shared/hooks/use-event-listener"
import { useLatest } from "@/shared/hooks/use-latest"

import type { FlowEditing, FlowEdits } from "./use-flow-edits"

/** Typing in a field (the drawer's name, a picker) keeps its own keys. */
function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false

  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)
}

/** The node editor in the side column keeps every key (its own pickers use Escape and Delete). */
function inEditor(target: EventTarget | null): boolean {
  return target instanceof Element && target.closest(".node-panel") !== null
}

export interface CanvasKeysInput {
  rootRef: RefObject<HTMLElement | null>
  searchRef: RefObject<HTMLInputElement | null>
  edits: FlowEdits
  editing: FlowEditing | null
  selected: string | null
  setSelected: (stepId: string | null) => void
  clearPicks: () => void
}

/** Listens for the canvas's keys on the document. */
export function useCanvasKeys(input: CanvasKeysInput): void {
  const { rootRef, searchRef, edits, editing, selected, setSelected, clearPicks } = input
  const keys = useLatest({ edits, editing, selected })

  useEventListener({
    target: "document",
    type: "keydown",
    handler: (event) => {
      if (event.defaultPrevented) return

      const within = event.target instanceof Node && rootRef.current?.contains(event.target)
      const onPage = event.target === document.body || within

      if (!onPage || inEditor(event.target)) return

      const { edits: now, editing: can, selected: open } = keys.current

      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "f") {
        event.preventDefault()
        searchRef.current?.focus()
        searchRef.current?.select()

        return
      }

      if (event.key === "Escape") {
        if (now.closeDialog()) return

        if (open) setSelected(null)
        else clearPicks()

        return
      }

      if (!can || isTyping(event.target)) return

      const mod = event.metaKey || event.ctrlKey
      const key = event.key.toLowerCase()

      if (mod && key === "z") {
        event.preventDefault()

        if (event.shiftKey) can.redo()
        else can.undo()
      } else if (mod && key === "y") {
        event.preventDefault()
        can.redo()
      } else if (mod && key === "c") {
        if (now.copy()) event.preventDefault()
      } else if (mod && key === "v") {
        event.preventDefault()
        now.paste()
      } else if (mod && key === "d") {
        event.preventDefault()
        now.duplicate()
      } else if (event.key === "Delete" || event.key === "Backspace") {
        event.preventDefault()
        now.deleteSelection()
      }
    },
  })
}
