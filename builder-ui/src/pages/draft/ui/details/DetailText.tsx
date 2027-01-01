/**
 * A message box with customer details as chips: the author
 * types words; details are chips that can be inserted at the caret (from the Insert menu) and
 * deleted whole, never typed as `{{ ctx.… }}`. The template is what `value` and `onChange`
 * carry; each chip holds its own template text, so writing the box back is lossless.
 *
 * A content-editable box: React draws it only when `value` differs from what the box already
 * shows (a language switch, an undo, another panel), so typing never loses the caret.
 */
import { forwardRef, useCallback, useImperativeHandle, useLayoutEffect, useRef } from "react"

import { parseTemplate, partSource, type TemplatePart } from "@/entities/flow"

/** What a parent can do to the detail text: focus it and add a detail at the caret. */
export interface DetailTextHandle {
  /** Insert a chip for `source` (a template piece) at the caret, or at the end. */
  insert: (source: string) => void
  focus: () => void
}

/** The template text, how to name and mark its details, and its labels. */
export interface DetailTextProps {
  value: string
  onChange: (text: string) => void
  /** The chip's words for a part. */
  label: (part: TemplatePart) => string
  /** Whether a part reads something not saved anywhere yet (drawn as a warning chip). */
  missing?: (part: TemplatePart) => boolean
  ariaLabel: string
  placeholder?: string
  testId?: string
  onFocusChange?: (focused: boolean) => void
}

const CHIP_SOURCE = "data-source"

interface ChipNodeInput {
  doc: Document
  part: TemplatePart
  label: string
  missing: boolean
}

function chipNode({ doc, part, label, missing }: ChipNodeInput): HTMLElement {
  const chip = doc.createElement("span")
  // A "when known" line that ends its own line (the agent note) is drawn as a line of its own.
  const line = part.kind === "when" && /\n\s*\{%-?\s*endif/.test(part.source)

  chip.className = `detail-chip detail-chip-${part.kind}${line ? " detail-chip-line" : ""}${missing ? " missing" : ""}`
  chip.contentEditable = "false"
  chip.setAttribute(CHIP_SOURCE, partSource(part))
  chip.setAttribute("data-testid", "detail-chip")
  chip.title = missing ? `${label}: no step before this one fills it yet` : label
  chip.textContent = label

  return chip
}

/** The template the box shows now. */
export function readBox(root: Node): string {
  let out = ""
  const visit = (node: Node, top: boolean) => {
    node.childNodes.forEach((child, index) => {
      if (child.nodeType === Node.TEXT_NODE) {
        out += (child.textContent ?? "").replace(/\u00a0/g, " ")

        return
      }

      if (!(child instanceof HTMLElement)) return

      const source = child.getAttribute(CHIP_SOURCE)

      if (source !== null) {
        out += source

        return
      }

      if (child.tagName === "BR") {
        // The browser's own last <br> (it keeps an empty last line visible) is not a line.
        if (!(top && index === node.childNodes.length - 1)) out += "\n"

        return
      }

      if (child.tagName === "DIV" || child.tagName === "P") {
        if (out !== "" && !out.endsWith("\n")) out += "\n"

        visit(child, false)

        return
      }

      visit(child, false)
    })
  }

  visit(root, true)

  return out
}

/** A template's text with each detail drawn as a chip, edited in place. */
export const DetailText = forwardRef<DetailTextHandle, DetailTextProps>(function DetailText(
  { value, onChange, label, missing, ariaLabel, placeholder, testId, onFocusChange },
  ref,
) {
  const box = useRef<HTMLDivElement>(null)
  const range = useRef<Range | null>(null)
  const draw = useCallback(() => {
    const root = box.current

    if (!root) return

    root.replaceChildren()

    for (const part of parseTemplate(value)) {
      if (part.kind === "text") root.append(document.createTextNode(part.text))
      else
        root.append(
          chipNode({ doc: document, part, label: label(part), missing: missing?.(part) ?? false }),
        )
    }
  }, [value, label, missing])

  useLayoutEffect(() => {
    const root = box.current

    if (!root) return

    // Redraw when the template differs, or when chip words changed (a slot was declared).
    const shown = readBox(root)
    // A chip's warning counts too: a detail declared or filled later is no longer a warning.
    const labels = [...root.querySelectorAll(`[${CHIP_SOURCE}]`)]
      .map((c) => `${c.textContent}${c.classList.contains("missing") ? "!" : ""}`)
      .join("\u0000")
    const wanted = parseTemplate(value)
      .flatMap((p) => (p.kind === "text" ? [] : [`${label(p)}${missing?.(p) ? "!" : ""}`]))
      .join("\u0000")

    if (shown !== value || labels !== wanted) draw()
  }, [value, label, missing, draw])

  const emit = () => {
    const root = box.current

    if (!root) return

    const text = readBox(root)

    if (text !== value) onChange(text)
  }

  const remember = () => {
    const selection = window.getSelection()
    const root = box.current

    if (!selection || selection.rangeCount === 0 || !root) return

    const current = selection.getRangeAt(0)

    if (root.contains(current.startContainer)) range.current = current.cloneRange()
  }

  useImperativeHandle(ref, () => ({
    focus: () => box.current?.focus(),
    insert: (source: string) => {
      const root = box.current

      if (!root) return

      const [part] = parseTemplate(source)

      if (!part) return

      const chip = chipNode({
        doc: document,
        part,
        label: label(part),
        missing: missing?.(part) ?? false,
      })
      let at = range.current

      if (!at || !root.contains(at.startContainer)) {
        at = document.createRange()
        at.selectNodeContents(root)
        at.collapse(false)
      }

      at.deleteContents()
      // Typing goes on right after the chip, in the text that follows it (an empty one at the end).
      at.insertNode(chip)
      let next = chip.nextSibling

      if (!(next instanceof Text)) {
        next = document.createTextNode("")
        chip.after(next)
      }

      const after = document.createRange()

      after.setStart(next, 0)
      after.collapse(true)
      range.current = after
      root.focus()
      const selection = window.getSelection()

      selection?.removeAllRanges()
      selection?.addRange(after)
      emit()
    },
  }))

  return (
    <div
      ref={box}
      className="detail-text"
      contentEditable
      suppressContentEditableWarning
      tabIndex={0}
      role="textbox"
      aria-multiline="true"
      aria-label={ariaLabel}
      data-placeholder={placeholder}
      data-empty={value === "" ? "true" : undefined}
      data-testid={testId}
      spellCheck
      onInput={emit}
      onKeyUp={remember}
      onMouseUp={remember}
      onFocus={() => onFocusChange?.(true)}
      onBlur={() => {
        remember()
        onFocusChange?.(false)
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault()
          document.execCommand("insertLineBreak")
          emit()
        }
      }}
      onPaste={(e) => {
        e.preventDefault()
        document.execCommand("insertText", false, e.clipboardData.getData("text/plain"))
      }}
    />
  )
})
