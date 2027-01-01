/**
 * The run on the graph, beside the test chat: the workflow being tried, small and
 * read-only, with the path the chat took lit, where it is now, and what each step received and
 * produced on hover. It follows the chat after each turn; the full canvas opens on the same run.
 */
import { useMemo, useState } from "react"
import { Link } from "react-router-dom"

import {
  NO_HIGHLIGHT,
  withPath,
  exitsOf,
  pathFromVisits,
  pathMarks,
  ownVisits,
} from "@/entities/flow"
import { type FlowFocus, FlowView, RUN_PARAM, runParam } from "@/features/flow-canvas"
import type { PreviewSession, PreviewTraversal } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import { canvasPath, worldRefLink } from "../../model/graph-links"
import { card, cardTitle, link as linkClass, small } from "../chat-look"

/** The two sides of Follow | Whole graph. */
const VIEWS = ["follow", "whole"] as const

/** The workflow beside a test chat, small and read only, with the chat's path lit. */
export function RunQuickView({
  previewId,
  session,
  spec,
  report,
}: {
  previewId: string
  session: PreviewSession | null
  spec: JsonObject | null
  report: PreviewTraversal | null
}) {
  const [shown, setShown] = useState(true)
  const [follow, setFollow] = useState(true)
  const ref = session?.installed_as ?? null
  const own = useMemo(() => (report && ref ? ownVisits(report, ref) : []), [report, ref])
  const highlight = useMemo(() => {
    if (!spec || !report || own.length === 0) return NO_HIGHLIGHT

    const marks = pathMarks(pathFromVisits({ spec, visits: own, exits: exitsOf(spec) }))

    return withPath({ highlight: NO_HIGHLIGHT, path: marks, run: { report, own, until: null } })
  }, [spec, report, own])
  const last = own.at(-1)
  const focus = useMemo<FlowFocus | null>(
    () =>
      follow && last && report
        ? { stepId: last.node_id, key: `${report.traversal.id}:${last.seq}`, select: false }
        : null,
    [follow, last, report],
  )

  if (!session || !spec) return null

  const link = ref ? worldRefLink(ref, session) : null
  const full =
    link && report
      ? `${canvasPath(link)}?${RUN_PARAM}=${encodeURIComponent(runParam({ previewId, traversalId: report.traversal.id }))}`
      : null

  return (
    <section
      className={cn(card, "w-full overflow-hidden")}
      aria-label="The chat on the graph"
      data-testid="run-quick"
    >
      <header className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 px-3.5 py-2.5">
        <h2 className={cn(cardTitle, "flex-1 whitespace-nowrap")}>On the graph</h2>
        {shown && (
          <ToggleGroup
            variant="segmented"
            aria-label="View"
            value={[follow ? "follow" : "whole"]}
            onValueChange={(next) => {
              const picked = VIEWS.find((v) => next.includes(v))

              if (picked) setFollow(picked === "follow")
            }}
          >
            <ToggleGroupItem value="follow">Follow</ToggleGroupItem>
            <ToggleGroupItem value="whole">Whole graph</ToggleGroupItem>
          </ToggleGroup>
        )}
        {full && (
          <Link
            to={full}
            className={cn(linkClass, "text-sm leading-[18px] whitespace-nowrap")}
            data-testid="run-open-canvas"
          >
            Open on full canvas
          </Link>
        )}
        <Button variant="ghost" size="sm" aria-expanded={shown} onClick={() => setShown((v) => !v)}>
          {shown ? "Hide" : "Show"}
        </Button>
      </header>
      {shown && (
        <>
          {session.stale && (
            <p className={cn(small, "px-3.5 pb-2")}>
              The draft changed since this test chat started, so some steps may not be drawn.
            </p>
          )}
          {/* The canvas keeps the builder's look until the draft editor moves over. */}
          <div className="builder-legacy h-[360px] border-t border-border">
            <FlowView
              key={follow ? "follow" : "whole"}
              compact
              spec={spec}
              name="The chat on the graph"
              highlight={highlight}
              focus={focus}
            />
          </div>
        </>
      )}
    </section>
  )
}
