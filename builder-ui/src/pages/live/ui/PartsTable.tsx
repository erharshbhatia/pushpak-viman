/** The reusable parts live workflows use, which live workflows reach each, and its open chats. */
import { Link } from "react-router-dom"

import { graphTitle } from "@/entities/flow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { useVersionUsage } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"

import type { LiveModel } from "../model/derive"
import { bodyRow, card, cardHeader, cardNote, cardTitle, headRow, link } from "./look"

/** A workflow by name (its title), never its id. */
function nameOfRef(ref: string, graphs: readonly GraphOverview[]): string {
  const graphId = ref.slice(0, ref.lastIndexOf("@"))
  const found = graphs.find((g) => g.graph_id === graphId)

  return found ? graphTitle(found) : graphId
}

export function PartsTable({
  model,
  graphs,
}: {
  model: LiveModel
  graphs: readonly GraphOverview[]
}) {
  const uses = model.subgraphs.flatMap((s) => s.uses.map((use) => ({ part: s, use })))

  return (
    <section aria-label="Reusable parts in use" className={card}>
      <header className={cardHeader}>
        <h2 className={cardTitle}>Reusable parts in use</h2>
        <span className={cardNote}>{uses.length}</span>
        <p className={cardNote}>
          · The parts live workflows use, and how many conversations are inside each one now.
        </p>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-left" data-testid="live-subgraphs">
          <thead>
            <tr className={headRow}>
              <th scope="col" className="w-[34%] px-5 font-medium">
                Part
              </th>
              <th scope="col" className="w-[120px] px-3 font-medium">
                Version
              </th>
              <th scope="col" className="px-3 font-medium">
                Used by
              </th>
              <th scope="col" className="w-[220px] px-5 text-right font-medium">
                Conversations inside it now
              </th>
            </tr>
          </thead>
          <tbody>
            {uses.length === 0 ? (
              <tr>
                <td colSpan={4} className="px-5 py-3.5 text-sm leading-sm text-text-tertiary">
                  No live workflow uses a reusable part.
                </td>
              </tr>
            ) : null}
            {uses.map(({ part, use }) => (
              <tr
                key={use.ref}
                data-testid={`live-sub-${part.graphId}`}
                className={cn(bodyRow, "h-11 align-middle text-sm leading-sm")}
              >
                <td className="px-5">
                  <Link
                    to={routes.graph(part.graphId)}
                    title={part.graphId}
                    className={cn(link, "font-medium")}
                  >
                    {part.title || part.graphId}
                  </Link>
                </td>
                <td className="px-3">
                  <Link to={routes.version(part.graphId, use.version)} className={link}>
                    version {use.version}
                  </Link>
                </td>
                <td className="px-3 text-text-secondary">
                  {use.roots.length > 0 ? (
                    use.roots.map((root) => nameOfRef(root, graphs)).join(", ")
                  ) : (
                    <span className="text-text-tertiary">no live workflow</span>
                  )}
                </td>
                <td className="px-5 text-right tabular-nums">
                  <UsageCount graphId={part.graphId} version={use.version} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function UsageCount({ graphId, version }: { graphId: string; version: number }) {
  const usage = useVersionUsage(graphId, version)

  if (usage.isPending) return <span className="text-text-tertiary">…</span>

  if (usage.isError) return <span className="text-text-tertiary">unavailable</span>

  return <span className="text-text">{usage.data.open_traversals}</span>
}
