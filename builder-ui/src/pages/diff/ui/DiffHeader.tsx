/**
 * The diff page's header: where it sits (Workflows / workflow / Compare versions), its name, the
 * two sides to compare (native selects: the e2e picks them with selectOption), the canvas marks
 * and a link to all versions.
 */
import { ArrowRightIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/shared/ui/breadcrumb"
import { buttonVariants } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"

import { KIND_LOOK } from "./look"

/** The two sides and the versions to pick from; `b` is null for the draft. */
export interface DiffPick {
  a: number
  b: number | null
  /** Newest first; empty until the workflow list loads. */
  versions: readonly number[]
  /** The draft can be picked: the workflow has one (or the list has not loaded yet). */
  offerDraft: boolean
  onPick: (next: { a?: number; b?: string }) => void
}

export function DiffHeader({
  graphId,
  title,
  pick,
  marks,
}: {
  graphId: string
  /** The workflow's title. */
  title: string
  /** Null: no sides to show (none in the link, or still loading). */
  pick: DiffPick | null
  /** Show what the canvas's marks mean (once the diff is drawn). */
  marks: boolean
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 border-b border-border bg-surface px-7 pt-5 pb-4.5">
      <div className="flex min-w-0 flex-col gap-2.5">
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem>
              <BreadcrumbLink render={<Link to={routes.library()} />}>Workflows</BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbLink render={<Link to={routes.graph(graphId)} />}>{title}</BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbPage>Compare versions</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-lg leading-lg font-semibold tracking-snug text-text">
            {title} · What changed
          </h1>
          {pick ? <Pickers pick={pick} /> : null}
          {pick ? (
            <span className="text-sm leading-[18px] text-text-tertiary">read-only</span>
          ) : null}
        </div>
      </div>
      <div className="flex items-center gap-2">
        {marks ? <Marks /> : null}
        <Link
          to={routes.graph(graphId)}
          className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
        >
          All versions
        </Link>
      </div>
    </header>
  )
}

function Pickers({ pick }: { pick: DiffPick }) {
  const from = pick.versions.length ? pick.versions : [pick.a]
  const toVersions = pick.b === null ? [] : [pick.b]
  const to = pick.versions.length ? pick.versions : toVersions

  return (
    <div className="flex items-center gap-1.5" data-testid="diff-pickers">
      <OptionSelect
        aria-label="Diff from"
        size="sm"
        className="text-sm font-medium"
        value={String(pick.a)}
        options={from.map((v) => ({ value: String(v), label: `Version ${v}` }))}
        onValueChange={(next) => pick.onPick({ a: Number(next) })}
      />
      <ArrowRightIcon aria-hidden="true" className="size-4 text-text-tertiary" />
      <OptionSelect
        aria-label="Diff to"
        size="sm"
        className="text-sm font-medium"
        value={pick.b === null ? "draft" : String(pick.b)}
        options={[
          ...(pick.offerDraft ? [{ value: "draft", label: "Your draft" }] : []),
          ...to.map((v) => ({ value: String(v), label: `Version ${v}` })),
        ]}
        onValueChange={(next) => pick.onPick({ b: next })}
      />
    </div>
  )
}

const MARKS = [
  { kind: "added", label: "Added", dot: "bg-success" },
  { kind: "removed", label: "Removed", dot: "bg-danger" },
  { kind: "changed", label: "Changed", dot: "bg-warning" },
] as const

/** What the canvas's +, − and ~ marks mean. */
function Marks() {
  return (
    <ul className="flex items-center gap-3.5 pr-2" data-testid="diff-legend" aria-label="Marks">
      {MARKS.map((m) => (
        <li key={m.kind} className="flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={cn(
              "flex size-3.5 items-center justify-center rounded-full font-mono text-[11px] leading-[14px] font-semibold text-white",
              m.dot,
            )}
          >
            {KIND_LOOK[m.kind].symbol}
          </span>
          <span className="text-sm leading-[18px] text-text-secondary">{m.label}</span>
        </li>
      ))}
    </ul>
  )
}
