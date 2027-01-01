/**
 * The left side of a version's Tests page: search, the Overview row, and every test with its
 * result from the last run. Picking a row shows that test on the right.
 */
import { ListChecksIcon, MagnifyingGlassIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/shared/ui/input-group"

import { outcomeOf } from "../../model/outcome"
import { OUTCOME_LOOK } from "./outcome-look"

/** One test as the list shows it. */
export interface TestRow {
  id: string
  title: string
  summary: string
  /** Its status in the last run, or undefined when the run did not include it. */
  status: string | undefined
}

const rowClass =
  "h-auto w-full items-start justify-start gap-2 px-2.5 py-2 text-left whitespace-normal aria-[current=page]:bg-primary-subtle"

export function TestList({
  rows,
  picked,
  onPick,
}: {
  rows: readonly TestRow[]
  picked: string | null
  onPick: (id: string | null) => void
}) {
  const [query, setQuery] = useState("")

  const wanted = query.trim().toLowerCase()
  const shown = rows.filter((r) => `${r.title} ${r.summary}`.toLowerCase().includes(wanted))

  return (
    <section
      aria-label="Tests of this version"
      className="flex w-[360px] shrink-0 flex-col gap-3 border-r border-border p-3"
    >
      <InputGroup>
        <InputGroupAddon>
          <MagnifyingGlassIcon aria-hidden="true" />
        </InputGroupAddon>
        <InputGroupInput
          aria-label="Find a test"
          placeholder="Find a test…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </InputGroup>
      <nav aria-label="Tests" className="flex flex-col gap-1">
        <Button
          variant="ghost"
          data-testid="version-tests-overview"
          aria-current={picked ? undefined : "page"}
          className={rowClass}
          onClick={() => onPick(null)}
        >
          <ListChecksIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span className="flex flex-col">
            <span className="text-sm leading-sm font-medium text-text">Overview</span>
            <span className="text-xs leading-xs text-text-tertiary">
              Run all tests and the last run’s report
            </span>
          </span>
        </Button>
        <p className="m-0 px-2.5 pt-2 text-xs leading-xs font-medium text-text-tertiary">
          {rows.length} {rows.length === 1 ? "test" : "tests"}
        </p>
        {wanted && shown.length === 0 ? (
          <p className="m-0 px-2.5 text-sm leading-sm text-text-tertiary">
            No test matches ‘{query.trim()}’.
          </p>
        ) : null}
        <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
          {shown.map((row) => {
            const look = OUTCOME_LOOK[outcomeOf(row.status)]
            const Mark = look.icon

            return (
              <li key={row.id}>
                <Button
                  variant="ghost"
                  data-testid="version-test-row"
                  data-scenario-id={row.id}
                  title={row.title || row.id}
                  aria-current={row.id === picked ? "page" : undefined}
                  className={rowClass}
                  onClick={() => onPick(row.id)}
                >
                  <Mark
                    weight="fill"
                    aria-hidden="true"
                    className={cn("mt-0.5 size-4 shrink-0", look.className)}
                  />
                  <span className="sr-only" data-testid="version-test-result">
                    {look.label}:
                  </span>
                  <span className="flex min-w-0 flex-col">
                    <span className="truncate text-sm leading-sm font-medium text-text">
                      {row.title || row.id}
                    </span>
                    {row.summary ? (
                      <span className="font-normal truncate text-xs leading-xs text-text-tertiary">
                        {row.summary}
                      </span>
                    ) : null}
                  </span>
                </Button>
              </li>
            )
          })}
        </ul>
      </nav>
    </section>
  )
}
