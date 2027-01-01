/**
 * A workflow's history: one plain line per thing that happened, newest
 * first — "4 Oct, 21:22 · Asha made version 1 live" — with runs of draft saves folded into one
 * line. Who did it shows only when it is a person; ids and checksums sit under "Engineering
 * details". Older pages load on demand.
 */
import { CaretRightIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import { shortDate } from "@/entities/flow"
import { useAuditTrail } from "@/entities/release"
import type { GraphEvent } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"

import { eventDetails, foldSaves, historyText } from "../model/history"
import { Refusal } from "./notices"

/** The dot's colour per kind of event: made live green, a version saved blue, the rest grey. */
function dotOf(kind: GraphEvent["kind"]): string {
  if (kind === "ACTIVATED") return "bg-success"

  if (kind === "PUBLISHED" || kind === "IMPORTED") return "bg-primary"

  if (kind === "RETIRED" || kind === "DEACTIVATED") return "bg-danger"

  return "bg-gray-300"
}

export function History({ graphId }: { graphId: string }) {
  const trail = useAuditTrail(graphId)

  if (trail.isPending)
    return <p className="px-5 py-4 text-sm leading-sm text-text-tertiary">Loading the history…</p>

  if (trail.isError)
    return (
      <div className="p-5">
        <Refusal error={trail.error} title="Could not load the history" />
      </div>
    )

  const lines = foldSaves(trail.data.pages.flatMap((p) => p.items))

  return (
    <div data-testid="audit-log" className="flex flex-col px-5 pt-1.5 pb-4">
      <ul className="flex flex-col divide-y divide-border">
        {lines.map(({ first: e, count }) => (
          <li
            key={e.event_id}
            data-testid="audit-event"
            data-kind={e.kind}
            className="flex flex-wrap items-baseline gap-x-4 gap-y-1 py-2.5 text-sm leading-sm"
          >
            <span className="w-[132px] shrink-0 whitespace-nowrap text-text-tertiary tabular-nums">
              {shortDate(e.at)}
            </span>
            <span
              aria-hidden="true"
              className={cn("size-2 shrink-0 self-center rounded-full", dotOf(e.kind))}
            />
            <span className="min-w-0 flex-1 text-gray-700">
              {historyText(e, count)}
              {e.version !== null && e.kind !== "DRAFT_SAVED" ? (
                <>
                  {" "}
                  <Link
                    to={routes.version(graphId, e.version)}
                    className="font-medium text-primary hover:text-primary-hover hover:underline"
                  >
                    view
                  </Link>
                </>
              ) : null}
            </span>
            <details className="group/eng text-xs leading-xs text-text-tertiary">
              <summary className="flex cursor-pointer list-none items-center justify-end gap-1 hover:text-text-secondary [&::-webkit-details-marker]:hidden">
                <CaretRightIcon
                  aria-hidden="true"
                  className="size-2.5 transition-transform duration-120 ease-out group-open/eng:rotate-90"
                />
                Engineering details
              </summary>
              <p className="mt-1.5 max-w-[520px] text-gray-700">
                <code className="font-mono">{e.kind}</code> · {e.actor} · {eventDetails(e)}
              </p>
            </details>
          </li>
        ))}
        {lines.length === 0 ? (
          <li className="py-2.5 text-sm leading-sm text-text-tertiary">Nothing yet.</li>
        ) : null}
      </ul>
      {trail.hasNextPage ? (
        <Button
          variant="outline"
          size="sm"
          className="mt-2 self-start"
          disabled={trail.isFetchingNextPage}
          onClick={() => void trail.fetchNextPage()}
        >
          Show older
        </Button>
      ) : null}
    </div>
  )
}
