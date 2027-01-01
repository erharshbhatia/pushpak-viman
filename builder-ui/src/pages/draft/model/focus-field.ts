/**
 * Scrolls an open node panel to the field a validation finding is about ("Duplicates is several
 * screens down, not scrolled to and not highlighted"). The panel marks
 * its fields with `data-field="<path>"` (generic fields), `data-testid="field-<path>"` (maps
 * and input lists) and `field-<map>-row-<name>` (one input of a tool or flow), and a way out's
 * row (`exit-row-<label>`, `edge-<label>`: a line clicked on the flow canvas); the
 * deepest marker found wins, and it is outlined for a moment.
 */
import { formatPath } from "./graph/session"

/** CSS selectors for `path` inside a node panel, most specific first. */
export function fieldSelectors(path: readonly (string | number)[]): string[] {
  const out: string[] = []

  for (let length = path.length; length > 0; length--) {
    const head = path.slice(0, length)
    const formatted = CSS_ESCAPE(formatPath(head))

    if (length >= 2 && typeof head[length - 1] === "string") {
      const parent = CSS_ESCAPE(formatPath(head.slice(0, -1)))

      out.push(`[data-testid="field-${parent}-row-${CSS_ESCAPE(String(head[length - 1]))}"]`)
    }

    out.push(`[data-field="${formatted}"]`, `[data-testid="field-${formatted}"]`)

    // One way out (`edges.<label>`): its row in "Where it goes", or its group of branches.
    if (length === 2 && head[0] === "edges" && typeof head[1] === "string") {
      const label = CSS_ESCAPE(head[1])

      out.push(`[data-testid="exit-row-${label}"]`, `[data-testid="edge-${label}"]`)
    }
  }

  return out
}

const QUOTE_OR_BACKSLASH = /["\\]/g

/** Quotes and backslashes escaped for an attribute value in double quotes. */
function CSS_ESCAPE(text: string): string {
  return text.replace(QUOTE_OR_BACKSLASH, "\\$&")
}

const FLASH = "field-flash"

/** What the author does next that means they have moved on from the step just made. */
const AUTHOR_EVENTS = ["pointerdown", "keydown", "input", "change"] as const

/**
 * Focuses the first field of the panel that opens for `nodeId` (a step just made from "＋ new
 * step here…": the author fills it in without finding it again); tries for a short while
 * because the panel mounts after the node is selected. Returns a cancel function.
 *
 * The author's next action (a press, a key, a typed or chosen value) ends the wait: a late focus
 * would otherwise land on this step's panel when it is opened again later, in the middle of
 * whatever the author is doing there (e.g. reopening an action search they just closed).
 */
export function focusFirstField(nodeId: string, tries = 20): () => void {
  let timer: ReturnType<typeof setTimeout> | null = null
  let left = tries
  const stop = () => {
    if (timer !== null) clearTimeout(timer)

    timer = null
    left = 0

    for (const type of AUTHOR_EVENTS) document.removeEventListener(type, stop, true)
  }
  const attempt = () => {
    timer = null
    const panel = document.querySelector(
      `[data-testid="node-panel"][data-node-id="${CSS_ESCAPE(nodeId)}"]`,
    )
    const field = panel?.querySelector<HTMLElement>(
      'textarea, select, input:not([type="hidden"]):not([type="checkbox"])',
    )

    if (field) {
      stop()
      field.focus()

      return
    }

    if (--left > 0) timer = setTimeout(attempt, 100)
    else stop()
  }

  attempt()

  if (left > 0) for (const type of AUTHOR_EVENTS) document.addEventListener(type, stop, true)

  return stop
}

interface ScrollToFieldInput {
  nodeId: string
  path: readonly (string | number)[]
  tries?: number
}

/**
 * Finds the field in the panel of `nodeId` and scrolls it into view; tries again for a short
 * while because the panel mounts after the node is selected. Returns a cancel function.
 */
export function scrollToField({ nodeId, path, tries = 20 }: ScrollToFieldInput): () => void {
  let timer: ReturnType<typeof setTimeout> | null = null
  let left = tries
  const attempt = () => {
    // The panel's node id is the step's id; the canvas may know it by another id, so any open
    // panel showing this step (or the only one open) is the one.
    const panel =
      document.querySelector(`[data-testid="node-panel"][data-node-id="${CSS_ESCAPE(nodeId)}"]`) ??
      document.querySelector('[data-testid="node-panel"]')
    const target = panel
      ? fieldSelectors(path)
          .map((selector) => panel.querySelector<HTMLElement>(selector))
          .find((el): el is HTMLElement => el !== null)
      : undefined

    if (target) {
      // A field under a folded "More options" is unfolded first.
      // SAFETY: the selector matches only <details> elements.
      for (
        let fold = target.closest<HTMLDetailsElement>("details:not([open])");
        fold;
        fold = fold.closest<HTMLDetailsElement>("details:not([open])")
      ) {
        fold.open = true
      }

      target.scrollIntoView({ block: "center" })
      target.classList.add(FLASH)
      timer = setTimeout(() => target.classList.remove(FLASH), 2000)

      return
    }

    if (--left > 0) timer = setTimeout(attempt, 100)
  }

  attempt()

  return () => {
    if (timer !== null) clearTimeout(timer)
  }
}
