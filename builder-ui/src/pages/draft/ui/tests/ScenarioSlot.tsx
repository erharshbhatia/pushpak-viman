import { DotsThreeIcon } from "@phosphor-icons/react"
import { useState, type ReactNode } from "react"

import { note } from "@/features/check-run"
import { cn } from "@/shared/lib/cn"
import { Badge } from "@/shared/ui/badge"
import { Button } from "@/shared/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/shared/ui/dropdown-menu"

import type { TestResult } from "../../model/tests/test-list"

/** How a result's round mark looks and reads: its fill, its glyph, and its words. */
interface ResultMark {
  className: string
  icon: string
  words: string
}

/** A test's result as a round mark, filled for a result. */
const RESULT_MARKS = {
  passed: { className: "bg-success", icon: "✓", words: "✓ passed" },
  failed: { className: "bg-danger", icon: "✗", words: "✗ failed" },
  error: { className: "bg-warning", icon: "!", words: "! could not run" },
} satisfies Record<TestResult, ResultMark>

/** The mark of a test not run yet: a hollow ring. */
const NOT_RUN_LOOK = "text-[18px] font-regular text-gray-400"

/**
 * A test as one row: its result, its name and what it does, then Run, Edit and a menu of the
 * rest (Duplicate, Move up, Move down, Delete…). Edit opens its form below the row;
 * Delete asks first.
 */
export function ScenarioSlot({
  generated,
  id,
  title,
  summary,
  highlighted,
  open,
  json,
  onDelete,
  confirming,
  onConfirm,
  onCancel,
  savesNow,
  result,
  resultStale,
  onRun,
  running,
  onDuplicate,
  onMove,
  first,
  last,
  children,
}: {
  generated: boolean
  id: string
  title: string
  summary: string
  highlighted: boolean
  open: boolean
  json: boolean
  onDelete: () => void
  confirming: boolean
  onConfirm: () => void
  onCancel: () => void
  /** Deleting saves at once (nothing else is unsaved). */
  savesNow: boolean
  /** Its result in the latest run, or null when that run did not include it. */
  result: TestResult | null
  /** That run was before the last change. */
  resultStale: boolean
  onRun: () => void
  running: boolean
  onDuplicate: () => void
  onMove: (by: -1 | 1) => void
  first: boolean
  last: boolean
  children: ReactNode
}) {
  const [editing, setEditing] = useState(open)
  const [menu, setMenu] = useState(false)
  const isOpen = editing || highlighted
  const act = (then: () => void) => () => {
    setMenu(false)
    then()
  }

  return (
    <div
      className={cn(
        "scenario-slot border-b border-border last:rounded-b-lg last:border-b-0",
        highlighted && "highlighted bg-blue-25 shadow-[inset_3px_0_0_var(--color-primary)]",
        isOpen && "is-open",
      )}
      data-scenario-id={id}
      data-testid={highlighted ? "new-test" : "scenario-slot"}
    >
      <div className={cn("flex items-start gap-3 py-3 pr-3 pl-4", isOpen && "bg-gray-25")}>
        <span
          className={cn(
            "mt-px flex size-[18px] shrink-0 items-center justify-center rounded-full text-[11px] leading-none font-semibold text-white",
            result ? RESULT_MARKS[result].className : NOT_RUN_LOOK,
            resultStale && "opacity-45",
          )}
          data-testid={result ? "test-result" : undefined}
          title={
            result
              ? `${RESULT_MARKS[result].words}${resultStale ? ", in the run before your last change" : ""}`
              : "Not run yet"
          }
        >
          <span aria-hidden="true">{result ? RESULT_MARKS[result].icon : "○"}</span>
          <span className="sr-only">
            {result
              ? `${RESULT_MARKS[result].words}${resultStale ? " (before your change)" : ""}`
              : "not run"}
          </span>
        </span>
        <button
          type="button"
          className="flex min-w-0 flex-1 cursor-pointer flex-col items-start gap-1 rounded-sm border-0 bg-transparent p-0 text-left"
          aria-expanded={isOpen}
          onClick={() => setEditing((v) => !v)}
        >
          <strong className="text-base leading-5 font-semibold text-text">
            {title || "Untitled test"}
          </strong>
          {generated || highlighted ? (
            <span className="flex flex-wrap items-center gap-1.5">
              {generated && <Badge variant="neutral">Generated</Badge>}
              {highlighted ? <Badge variant="brand">new — ready to run</Badge> : null}
            </span>
          ) : null}
          {summary || json ? (
            <span className="flex w-full min-w-0 items-center text-sm leading-[18px] text-text-tertiary">
              {summary && (
                <span className="min-w-0 truncate" data-testid="scenario-summary" title={summary}>
                  {summary}
                </span>
              )}
              {json && (
                <span className="shrink-0 whitespace-pre"> · part of it is shown as JSON</span>
              )}
            </span>
          ) : null}
        </button>
        <span className="flex w-[168px] shrink-0 items-center justify-end gap-1.5">
          <Button
            variant="ghost"
            size="sm"
            data-testid="scenario-run"
            disabled={running}
            title="Run only this test (a run of some tests does not count for going live)"
            onClick={onRun}
          >
            Run
          </Button>
          <Button
            variant="outline"
            size="sm"
            className="scenario-edit"
            data-testid="scenario-edit"
            aria-expanded={isOpen}
            onClick={() => setEditing((v) => !v)}
          >
            {isOpen ? "Close" : "Edit"}
          </Button>
          <DropdownMenu open={menu} onOpenChange={setMenu}>
            <DropdownMenuTrigger
              render={<Button variant="ghost" size="icon-sm" />}
              aria-label="More actions"
              data-testid="scenario-more"
            >
              <DotsThreeIcon weight="bold" aria-hidden="true" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-[168px]">
              <DropdownMenuItem data-testid="scenario-duplicate" onClick={act(onDuplicate)}>
                Duplicate
              </DropdownMenuItem>
              <DropdownMenuItem disabled={first} onClick={act(() => onMove(-1))}>
                Move up
              </DropdownMenuItem>
              <DropdownMenuItem disabled={last} onClick={act(() => onMove(1))}>
                Move down
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                variant="destructive"
                data-testid="scenario-row-delete"
                onClick={act(onDelete)}
              >
                Delete…
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </span>
      </div>
      {confirming && (
        <div
          className={cn(note.danger, "mx-3 mb-3")}
          role="alertdialog"
          aria-label="Delete test"
          data-testid="delete-test-confirm"
        >
          <span className="flex-1">
            Delete ‘{title || "Untitled test"}’?{" "}
            {savesNow
              ? "It is removed from the saved tests now."
              : "It goes when you save your changes."}
          </span>{" "}
          <Button variant="destructive" size="sm" data-testid="delete-test-yes" onClick={onConfirm}>
            Delete
          </Button>
          <Button variant="ghost" size="sm" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      )}
      {/* Kept in the page while closed (hidden), so a closed test keeps what was typed in it. */}
      <div className="scenario-body border-t border-border pt-5 pr-6 pb-6 pl-12" hidden={!isOpen}>
        {children}
      </div>
    </div>
  )
}
