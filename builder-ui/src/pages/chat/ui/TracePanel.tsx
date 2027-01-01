/**
 * The trace column: one row per outbound message, newest first. Each row
 * leads with one plain line (what the turn was understood as, `explainRow`) and, in a
 * preview, the step it came from; how the turn was bound (layer, act, policy rule, shortcut),
 * the root graph — linked to that graph's active version on the canvas — and the traversal id,
 * copyable, sit under "Engineering details". A preview passes its own `graphLink` (the
 * exact version or draft, focused on the asking node) and opens the traversal report from
 * `onTraversal`.
 */
import { useState, type ReactNode } from "react"
import { Link } from "react-router-dom"

import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"

import { time } from "../lib/clock-time"
import { explainRow, type TraceRow } from "../model/conversation-trace"
import { PINNED_NOTE } from "../model/live-version-note"
import { card, cardTitle, code, facts, foldSummary, link, muted, small } from "./chat-look"

/** A workflow named by its id, when no titles are given. */
const byGraphId = (graphId: string) => graphId

/** A graph's active version by id (none when it is not live). */
export type ActiveVersionOf = (graphId: string) => number | null | undefined

/** The trace column: what each reply was understood as, newest first. */
export function TracePanel({
  rows,
  activeOf,
  graphLink,
  onTraversal,
  titleOf = byGraphId,
}: {
  rows: readonly TraceRow[]
  activeOf: ActiveVersionOf
  /** The target graph cell of a row (default: the graph's active version). */
  graphLink?: (row: TraceRow) => ReactNode
  /** Open the traversal's report (previews). */
  onTraversal?: (traversalId: string) => void
  /** A workflow's title by graph id (the plain line names it). */
  titleOf?: (graphId: string) => string
}) {
  const linkOf = (row: TraceRow): ReactNode => {
    if (graphLink) return graphLink(row)

    return row.targetGraph ? <GraphLink graphId={row.targetGraph} activeOf={activeOf} /> : "—"
  }

  return (
    <aside
      className={cn(card, "flex max-h-[80vh] w-full flex-col overflow-hidden")}
      aria-label="Trace"
    >
      <h2 className={cn(cardTitle, "border-b border-border px-3.5 py-2.5")}>
        What the bot understood
      </h2>
      <div className="min-h-0 overflow-y-auto">
        {rows.length === 0 && (
          <p className={cn(muted, "px-3.5 py-3 text-sm leading-sm")}>
            Each reply shows here with what the customer’s turn was understood as.
          </p>
        )}
        <ol>
          {rows.toReversed().map((row) => (
            <TraceItem
              key={row.messageId}
              row={row}
              link={graphLink || row.targetGraph ? linkOf(row) : null}
              onTraversal={onTraversal}
              titleOf={titleOf}
            />
          ))}
        </ol>
      </div>
    </aside>
  )
}

/** One reply: what the turn was understood as, the step it came from, and the details. */
function TraceItem({
  row,
  link: stepLink,
  onTraversal,
  titleOf,
}: {
  row: TraceRow
  /** The step or workflow it came from, or null when there is none to link. */
  link: ReactNode
  onTraversal?: (traversalId: string) => void
  titleOf: (graphId: string) => string
}) {
  const traversalId = row.traversalId

  return (
    <li
      className="flex flex-col gap-1 border-b border-border px-3.5 py-3 last:border-b-0"
      data-testid="trace-row"
    >
      <div className="flex gap-2 text-sm leading-[18px]">
        <span className="shrink-0 font-mono text-xs leading-[18px] text-text-tertiary">
          {time(row.at)}
        </span>
        <span className="min-w-0 break-words text-text">{row.text}</span>
      </div>
      <p className="text-sm leading-[18px] text-text-secondary" data-testid="trace-plain">
        {explainRow(row, titleOf)}
      </p>
      {stepLink === null ? null : (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm leading-[18px] [&_a]:font-medium [&_a]:text-primary [&_a:hover]:underline">
          {stepLink}
          {traversalId && onTraversal && (
            <Button
              variant="outline"
              size="sm"
              data-testid="trace-open-traversal"
              onClick={() => onTraversal(traversalId)}
            >
              What happened
            </Button>
          )}
        </div>
      )}
      <details data-testid="trace-details">
        <summary className={foldSummary}>Engineering details</summary>
        <div className="mt-1.5 flex flex-col gap-1.5">
          {row.source === "turn" ? (
            <dl className={facts}>
              <Fact name="layer" value={row.layer} />
              <Fact name="act" value={row.act} />
              <Fact name="policy rule" value={row.policyRule} />
              <Fact name="shortcut" value={row.shortcut} />
            </dl>
          ) : (
            <p className={small}>Opening or background reply (no inbound turn)</p>
          )}
          <dl className={facts}>
            <dt>target graph</dt>
            <dd>
              <code className={code}>{row.targetRef ?? row.targetGraph ?? "—"}</code>
            </dd>
            <dt>traversal</dt>
            <dd>{traversalId ? <CopyId id={traversalId} /> : "—"}</dd>
          </dl>
        </div>
      </details>
    </li>
  )
}

function Fact({ name, value }: { name: string; value: string | null }) {
  return (
    <>
      <dt>{name}</dt>
      <dd>{value ? <code className={code}>{value}</code> : "—"}</dd>
    </>
  )
}

/** A link to the workflow a reply came from, in words; the version ref is only a tooltip. */
function GraphLink({ graphId, activeOf }: { graphId: string; activeOf: ActiveVersionOf }) {
  const active = activeOf(graphId)

  return active ? (
    <Link
      to={routes.version(graphId, active)}
      className={link}
      data-testid="trace-graph-link"
      data-ref={`${graphId}@${active}`}
      title={`${PINNED_NOTE} (${graphId}@${active})`}
    >
      Open the live version
    </Link>
  ) : (
    <Link
      to={routes.graph(graphId)}
      className={link}
      data-testid="trace-graph-link"
      data-ref={graphId}
      title={graphId}
    >
      Open the workflow
    </Link>
  )
}

function CopyId({ id }: { id: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle")
  const copy = () => {
    void navigator.clipboard
      .writeText(id)
      .then(() => setState("copied"))
      .catch(() => setState("failed"))
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <code data-testid="trace-traversal" className={cn(code, "break-all select-all")}>
        {id}
      </code>
      <Button variant="outline" size="sm" onClick={copy} aria-label="Copy traversal id">
        {state === "copied" ? "Copied" : "Copy"}
      </Button>
      {state === "failed" && <span className={muted}> select and copy it</span>}
    </span>
  )
}
