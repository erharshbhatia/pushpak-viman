/**
 * A collapsible section of the Tests tab: a heading that says what is inside ("Coverage · 15 of
 * 178 ways covered") and opens or closes it. Its content stays in the page while closed (only
 * hidden), so nothing inside loses its state. Each section remembers, per browser, whether it
 * was left open.
 */
import { CaretRightIcon } from "@phosphor-icons/react"
import { useState, type ReactNode } from "react"

import { card } from "@/features/check-run"
import { cn } from "@/shared/lib/cn"
import { isBoolean, isObject } from "@/shared/lib/guards"

const KEY = "builder.tests.sections"

function remembered(): Record<string, boolean> {
  try {
    const raw = window.localStorage.getItem(KEY)

    if (!raw) return {}

    const stored: unknown = JSON.parse(raw)

    // Written by `remember` below (each section's id and whether it was left open); anything
    // else in storage is ignored, never trusted.
    if (!isObject(stored)) return {}

    return Object.fromEntries(
      Object.entries(stored).filter((entry): entry is [string, boolean] => isBoolean(entry[1])),
    )
  } catch {
    return {}
  }
}

function remember(id: string, open: boolean): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify({ ...remembered(), [id]: open }))
  } catch {
    // Storage blocked: the choice holds for this page.
  }
}

/** A section of the Tests tab that opens and closes, and remembers which it was left. */
export function Section({
  id,
  title,
  meta,
  help,
  defaultOpen = false,
  openOn = null,
  forceOpen = false,
  children,
}: {
  id: string
  title: string
  /** A short line beside the title: what is inside, at a glance. */
  meta?: ReactNode
  /** A help link after the heading's button (a link cannot sit inside a button). */
  help?: ReactNode
  defaultOpen?: boolean
  /** Opens the section each time this changes to a new value (e.g. a new run's id). */
  openOn?: string | null
  /** Kept open (e.g. while it holds only a short note). */
  forceOpen?: boolean
  children: ReactNode
}) {
  const [chosen, setChosen] = useState(() => remembered()[id] ?? defaultOpen)
  const [seen, setSeen] = useState(openOn)

  if (openOn !== seen) {
    setSeen(openOn)

    if (openOn !== null) setChosen(true)
  }

  const open = forceOpen || chosen

  return (
    <section
      className={cn(card, "tests-section", open && "is-open")}
      id={id}
      data-testid={`section-${id}`}
    >
      <h2 className="m-0 flex items-center gap-2.5 pr-4 text-base leading-5 font-regular">
        <button
          type="button"
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 rounded-lg border-0 bg-transparent py-3.5 pl-4 text-left font-regular"
          aria-expanded={open}
          aria-controls={`${id}-body`}
          onClick={() => {
            remember(id, !open)
            setChosen(!open)
          }}
        >
          <CaretRightIcon
            aria-hidden="true"
            className={cn(
              "size-3 shrink-0 text-text-tertiary transition-transform duration-120 ease-out",
              open && "rotate-90",
            )}
          />
          <span className="text-base leading-5 font-semibold text-text">{title}</span>
          {meta && (
            <span className="flex min-w-0 items-center gap-2.5 text-sm leading-[18px] font-regular text-text-tertiary">
              {meta}
            </span>
          )}
        </button>
        {help}
      </h2>
      <div className="border-t border-border p-4" id={`${id}-body`} hidden={!open}>
        {children}
      </div>
    </section>
  )
}
