/**
 * The live workflows by name: where each stands, how customers start
 * it, where, and a test chat or a chat as a customer today; the workflows that are not live in
 * one line at the foot.
 */
import { Fragment } from "react"
import { Link } from "react-router-dom"

import { authorChannels, channelLabel } from "@/entities/flow"
import { ORCHESTRATOR } from "@/shared/config/chat-target"
import { previewChatPath, routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Badge } from "@/shared/ui/badge"
import { buttonVariants } from "@/shared/ui/button"

import type { IntentInfo, RootRow } from "../model/derive"
import { bodyRow, card, cardHeader, cardNote, cardTitle, headRow, link } from "./look"

export function LiveTable({
  live,
  notLive,
}: {
  live: readonly RootRow[]
  notLive: readonly RootRow[]
}) {
  return (
    <section aria-label="Live workflows" className={card}>
      <header className={cardHeader}>
        <h2 className={cardTitle}>Live workflows</h2>
        <span className={cardNote}>{live.length}</span>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-left" data-testid="live-roots">
          <thead>
            <tr className={headRow}>
              <th scope="col" className="w-[180px] px-5 font-medium">
                Workflow
              </th>
              <th scope="col" className="w-[150px] px-3 font-medium">
                Status
              </th>
              <th scope="col" className="px-3 font-medium">
                Customers start it by
              </th>
              <th scope="col" className="w-[130px] px-3 font-medium">
                Where
              </th>
              <th scope="col" className="w-[290px] px-5 text-right font-medium">
                Try it
              </th>
            </tr>
          </thead>
          <tbody>
            {live.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-5 py-3.5 text-sm leading-sm text-text-tertiary">
                  Nothing is live yet.
                </td>
              </tr>
            ) : null}
            {live.map((row) => (
              <LiveRow key={row.graphId} row={row} />
            ))}
          </tbody>
        </table>
      </div>
      {notLive.length > 0 ? <NotLive rows={notLive} /> : null}
    </section>
  )
}

function LiveRow({ row }: { row: RootRow }) {
  const channels = authorChannels(row.channels)

  return (
    <tr data-testid={`live-root-${row.graphId}`} className={bodyRow}>
      <td className="px-5 py-3.5">
        <Link
          to={routes.graph(row.graphId)}
          className="text-sm leading-sm font-medium text-text hover:text-primary hover:underline"
        >
          {row.title}
        </Link>
      </td>
      <td className="px-3 py-3.5">
        <StatusBadge row={row} />
      </td>
      <td className="px-3 py-3.5">
        {row.intents.length === 0 ? (
          <span className="text-sm leading-sm text-text-tertiary">nothing yet</span>
        ) : null}
        <ul className="flex flex-col gap-2">
          {row.intents.map((intent) => (
            <StartedBy key={intent.id} intent={intent} />
          ))}
        </ul>
      </td>
      <td className="px-3 py-3.5 text-sm leading-sm text-text-secondary">
        {channels.length > 0 ? channels.map(channelLabel).join(", ") : "Everywhere"}
      </td>
      <td className="px-5 py-3">
        {row.active === null ? null : <TryIt graphId={row.graphId} version={row.active} />}
      </td>
    </tr>
  )
}

/** One way a customer starts it: what they say, how many example phrases, the main menu. */
function StartedBy({ intent }: { intent: IntentInfo }) {
  const examples =
    intent.examples > 0
      ? `${intent.examples} example ${intent.examples === 1 ? "phrase" : "phrases"}`
      : null
  const menu = intent.buttons.length > 0 ? "or from the main menu" : null
  const meta = [examples, menu].filter((part) => part !== null)

  return (
    <li className="flex flex-col gap-0.5">
      <span className="text-sm leading-sm text-gray-700">
        saying they want “{intent.description || "this"}”
      </span>
      {meta.length > 0 ? (
        <span className="text-xs leading-xs text-text-tertiary">{meta.join(" · ")}</span>
      ) : null}
    </li>
  )
}

function StatusBadge({ row }: { row: RootRow }) {
  if (row.status === "offered")
    return (
      <Badge variant="success" dot>
        Live · version {row.active}
      </Badge>
    )

  if (row.status === "loading")
    return <span className="text-sm leading-sm text-text-tertiary">loading…</span>

  if (row.status === "intent-clash")
    return (
      <Badge
        variant="warning"
        title={row.clash?.intents.join(", ")}
        className="h-auto py-0.5 whitespace-normal"
      >
        Not offered: another live workflow already answers the same request
      </Badge>
    )

  return <Badge variant="neutral">Not live</Badge>
}

/**
 * A test chat on this version (a preview on test systems) and a chat as a customer would have
 * today (the live routing), as the chat button's short form gave them.
 */
function TryIt({ graphId, version }: { graphId: string; version: number }) {
  return (
    <span className="flex justify-end gap-1.5 whitespace-nowrap" data-testid="chat-with">
      <Link
        to={previewChatPath({ kind: "version", graphId, version })}
        title="A test chat on test systems: nothing reaches real customers or real systems."
        className={cn(buttonVariants({ variant: "ghost", size: "sm" }))}
      >
        Test chat
      </Link>
      <Link
        to={routes.chat(ORCHESTRATOR)}
        title="Chat as a customer would today: only live workflows answer, on the real systems."
        className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
      >
        As a customer today
      </Link>
    </span>
  )
}

/** The workflows with no live version, linked, and how to offer one. */
function NotLive({ rows }: { rows: readonly RootRow[] }) {
  return (
    <p
      data-testid="live-not-live"
      className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-border bg-gray-25 px-5 py-3 text-sm leading-sm text-text-secondary"
    >
      <Badge variant="neutral">
        Not live: {rows.length} {rows.length === 1 ? "workflow" : "workflows"}
      </Badge>
      <span>
        {rows.map((r, i) => (
          <Fragment key={r.graphId}>
            {i > 0 ? ", " : ""}
            <Link to={routes.graph(r.graphId)} className={cn(link, "font-medium")}>
              {r.title}
            </Link>
          </Fragment>
        ))}
        . Open one and press “Go live” to offer it.
      </span>
    </p>
  )
}
