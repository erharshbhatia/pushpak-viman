/**
 * A workflow's versions as Live / Ready / Previous / Draft, with
 * dates, authors (when the engine knows a person, not `local` or a worker) and change notes,
 * instead of check ids, checksums and worker hosts:
 * - the live version, with "Undo go-live" (back to the version live before it, confirmed) and
 *   "Take offline…" (no version is live, so customers can no longer start it; conversations
 * already running finish on their version; making a version live brings it back; confirmed
 * first). An offline workflow says so;
 * - versions saved but not live ("Make live", confirmed) and earlier ones, each retirable;
 * - a subgraph's versions are "available to other workflows", each with the workflows that use
 *   it (its callers); retiring one that live workflows use warns first and asks to confirm;
 * - the draft, with a link to it and to its changes.
 * Refs, checksums and usage counts sit under "Engineering details" per version (activate any
 * PUBLISHED root version; retire one that is not active; retired ones never come back, and running
 * conversations keep their version).
 */
import {
  CaretRightIcon,
  ChatCircleTextIcon,
  GitDiffIcon,
  PencilSimpleIcon,
  UserIcon,
} from "@phosphor-icons/react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useState, type ReactNode } from "react"
import { Link, useLocation } from "react-router-dom"

import { graphTitleFor as graphTitle } from "@/entities/flow"
import { useActivate, useAuditTrail, noteOf } from "@/entities/release"
import { GROUP_LOOK, versionGroup } from "@/entities/version"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphOverview, VersionSummary } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import {
  queryKeys,
  useDraftList,
  useGraphs,
  useVersionCallers,
  useVersions,
  useVersionUsage,
} from "@/shared/api/builder/queries"
import { ORCHESTRATOR } from "@/shared/config/chat-target"
import { previewChatPath, routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Badge } from "@/shared/ui/badge"
import { Button, buttonVariants } from "@/shared/ui/button"

import { activationsOf, byline, justPublishedOf, undoTarget } from "../model/versions"
import { Done, Refusal } from "./notices"
import { ActivateDialog, RetireDialog, TakeOfflineDialog, type Activation } from "./VersionDialogs"

/** A link in running text: underlined, so it reads as clickable before the pointer gets there. */
const textLink =
  "font-medium text-primary underline decoration-primary/40 underline-offset-2 hover:text-primary-hover hover:decoration-primary"

export function Versions({ graphId }: { graphId: string }) {
  const graphs = useGraphs()
  const drafts = useDraftList()
  const location = useLocation()
  const activate = useActivate(graphId)
  const offline = useTakeOffline(graphId)
  const trail = useAuditTrail(graphId)
  const [confirm, setConfirm] = useState<Activation | null>(null)
  const [retiring, setRetiring] = useState<number | null>(null)
  const [takingOffline, setTakingOffline] = useState(false)

  const just = justPublishedOf(location.state)

  if (graphs.isPending)
    return <p className="px-5 py-4 text-sm leading-sm text-text-tertiary">Loading versions…</p>

  if (graphs.isError)
    return (
      <div className="p-5">
        <Refusal error={graphs.error} title="Could not load the versions" />
      </div>
    )

  const graph = graphs.data.find((g) => g.graph_id === graphId)

  if (!graph) return null

  const title = graphTitle(graphs.data, graphId)
  const root = graph.kind === "ROOT"
  const newestFirst = graph.versions.toSorted((a, b) => b.version - a.version)
  const draft = drafts.data?.find((d) => d.graph_id === graphId) ?? null
  const back = undoTarget(graph, activationsOf(trail.data?.pages.flatMap((p) => p.items) ?? []))
  const shown = newestFirst.filter((v) => v.status !== "RETIRED")
  const retired = newestFirst.filter((v) => v.status === "RETIRED")
  const showJust =
    just !== null &&
    !activate.isSuccess &&
    !offline.isSuccess &&
    !takingOffline &&
    retiring === null &&
    graph.active === (just.live ? just.version : graph.active)

  // Only the newest action's result shows.
  const startActivation = (next: Activation) => {
    offline.reset()
    setConfirm(next)
  }

  return (
    <div data-testid="version-actions" className="divide-y divide-border">
      <Notes>
        {showJust ? (
          <Done testId="publish-result">
            {justWords({ just, title, root })}
            {just.live && back !== null && graph.active === just.version ? (
              <>
                {" "}
                <Button
                  variant="link"
                  className="align-baseline text-sm"
                  onClick={() => startActivation({ version: back, undo: true })}
                >
                  Undo
                </Button>
              </>
            ) : null}
          </Done>
        ) : null}
        {graph.versions.length === 0 ? (
          <p className="text-sm leading-sm text-text-tertiary">Nothing has gone live yet.</p>
        ) : null}
        {root && graph.active === null && shown.some((v) => v.status === "PUBLISHED") ? (
          <p
            className="rounded-md border border-warning-border bg-warning-bg px-4 py-3 text-sm leading-xs text-warning-text"
            data-testid="offline-note"
          >
            Offline: no version is live, so customers cannot start this workflow. Make a version
            live to bring it back.
          </p>
        ) : null}
        {activate.isError && !confirm ? (
          <Refusal error={activate.error} title="Could not make it live" />
        ) : null}
        {activate.isSuccess ? (
          <Done testId="activate-result">
            {activate.data.changed
              ? `Version ${activate.data.ref.split("@")[1] ?? ""} is live${
                  activate.data.previous !== null
                    ? ` (it was version ${activate.data.previous})`
                    : ""
                }.`
              : "That version was already live."}
          </Done>
        ) : null}
        {offline.isSuccess ? (
          <Done testId="offline-result">
            {offline.data.changed
              ? `‘${title}’ is offline.${
                  offline.data.open_traversals > 0
                    ? ` ${offline.data.open_traversals} conversation${offline.data.open_traversals === 1 ? "" : "s"} in progress finish on version ${offline.data.previous}.`
                    : ""
                }`
              : `‘${title}’ was already offline.`}
            {offline.data.notes.map((note) => (
              <span key={note} className="text-text-secondary">
                {" "}
                {note}
              </span>
            ))}
          </Done>
        ) : null}
      </Notes>

      {draft ? (
        <Row testId="version-draft" badge={<Badge variant="warning">Draft</Badge>}>
          <span>
            Your changes, saved {byline({ at: draft.updated_at, actor: draft.updated_by })}.
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to={routes.draft(graphId)}
              className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
            >
              <PencilSimpleIcon aria-hidden="true" />
              Open the draft
            </Link>
            {graph.active !== null ? (
              <Link
                to={routes.diff({ graphId, a: graph.active, b: "draft" })}
                className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
              >
                <GitDiffIcon aria-hidden="true" />
                Compare with live
              </Link>
            ) : null}
          </div>
        </Row>
      ) : null}

      {shown.map((v) => (
        <VersionRow
          key={v.version}
          graph={graph}
          summary={v}
          canUndo={back}
          onMakeLive={() => startActivation({ version: v.version, undo: false })}
          onUndo={() => {
            if (back !== null) startActivation({ version: back, undo: true })
          }}
          onRetire={() => {
            activate.reset()
            offline.reset()
            setRetiring(v.version)
          }}
          onTakeOffline={() => {
            activate.reset()
            offline.reset()
            setTakingOffline(true)
          }}
        />
      ))}

      {retired.length > 0 ? (
        <details className="group/retired divide-y divide-border" data-testid="versions-retired">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 px-5 py-3 text-sm leading-sm text-text-secondary hover:bg-gray-25 [&::-webkit-details-marker]:hidden">
            <CaretRightIcon
              aria-hidden="true"
              className="size-3 transition-transform duration-120 ease-out group-open/retired:rotate-90"
            />
            {retired.length} retired version{retired.length === 1 ? "" : "s"}
          </summary>
          {retired.map((v) => (
            <VersionRow key={v.version} graph={graph} summary={v} canUndo={null} />
          ))}
        </details>
      ) : null}

      <p className="flex items-center gap-2 bg-gray-25 px-5 py-3 text-xs leading-xs text-text-tertiary">
        <HelpLink
          to={helpRef.topic({ topic: TOPICS.tasks, anchor: "undo" })}
          label="undo a release"
          testId="help-versions"
        />
        Undo, versions and what “live” means
      </p>

      {confirm ? (
        <ActivateDialog
          activation={confirm}
          title={title}
          activate={activate}
          onClose={() => setConfirm(null)}
        />
      ) : null}
      {retiring !== null ? (
        <RetireDialog
          graph={graph}
          title={title}
          version={retiring}
          onClose={() => setRetiring(null)}
        />
      ) : null}
      {takingOffline ? (
        <TakeOfflineDialog
          graph={graph}
          title={title}
          offline={offline}
          onClose={() => setTakingOffline(false)}
        />
      ) : null}
    </div>
  )
}

interface JustWordsInput {
  just: NonNullable<ReturnType<typeof justPublishedOf>>
  title: string
  root: boolean
}

function justWords({ just, title, root }: JustWordsInput): string {
  if (just.live) return `‘${title}’ is live (version ${just.version}).`

  return root
    ? `Version ${just.version} of ‘${title}’ is saved and ready; it is not live.`
    : `Version ${just.version} of ‘${title}’ is available to other workflows.`
}

/** Results and notes above the rows; draws nothing when there are none. */
function Notes({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-3 px-5 py-4 empty:hidden">{children}</div>
}

/** A row of the list: the badge column, then what the row says and does. */
function Row({
  testId,
  group,
  badge,
  highlight = false,
  children,
}: {
  testId: string
  group?: string
  badge: ReactNode
  /** The live version: a green card inside the list, so it stands out from the rest. */
  highlight?: boolean
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        "flex gap-4 px-5 py-3.5",
        highlight && "m-3 rounded-lg border border-success-border bg-success-bg/60 px-4",
      )}
      data-testid={testId}
      data-group={group}
    >
      <div className="w-[104px] shrink-0 pt-px">{badge}</div>
      <div className="flex min-w-0 flex-1 flex-col gap-2.5 text-sm leading-sm text-gray-700">
        {children}
      </div>
    </div>
  )
}

function VersionRow({
  graph,
  summary,
  canUndo,
  onMakeLive,
  onUndo,
  onRetire,
  onTakeOffline,
}: {
  graph: GraphOverview
  summary: VersionSummary
  canUndo: number | null
  onMakeLive?: () => void
  onUndo?: () => void
  onRetire?: () => void
  onTakeOffline?: () => void
}) {
  const graphId = graph.graph_id
  const group = versionGroup(graph, summary)
  const look = GROUP_LOOK[group]
  const note = noteOf(summary)
  const live = group === "live"
  const canMakeLive = graph.kind === "ROOT" && summary.status === "PUBLISHED" && !live

  return (
    <Row
      testId={`version-row-${summary.version}`}
      group={group}
      highlight={live}
      badge={
        <Badge variant={look.tone} dot={live}>
          {look.label}
        </Badge>
      }
    >
      <span>
        <Link
          to={routes.version(graphId, summary.version)}
          className="text-md leading-md font-semibold text-primary hover:text-primary-hover hover:underline"
        >
          Version {summary.version}
        </Link>{" "}
        · {byline({ at: summary.published_at, actor: summary.published_by })}
        {note ? <span className="text-text-secondary"> · ‘{note}’</span> : null}
      </span>
      {graph.kind === "SUBGRAPH" && summary.status !== "RETIRED" ? (
        <UsedBy graphId={graphId} version={summary.version} />
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        {live && onUndo ? (
          <Button
            variant="outline"
            size="sm"
            data-testid="undo-go-live"
            disabled={canUndo === null}
            title={canUndo === null ? "There is no earlier version to go back to" : undefined}
            onClick={onUndo}
          >
            Undo go-live
          </Button>
        ) : null}
        {live && onTakeOffline ? (
          <Button variant="outline" size="sm" data-testid="take-offline" onClick={onTakeOffline}>
            Take offline…
          </Button>
        ) : null}
        {canMakeLive && onMakeLive ? (
          <Button variant="outline" size="sm" onClick={onMakeLive}>
            {graph.active !== null && summary.version < graph.active
              ? `Go back to version ${summary.version}…`
              : "Make live…"}
          </Button>
        ) : null}
        {summary.status === "PUBLISHED" && !live && onRetire ? (
          <Button variant="outline" size="sm" className="text-danger-text" onClick={onRetire}>
            Retire…
          </Button>
        ) : null}
        {summary.status !== "RETIRED" ? (
          <>
            {live ? <span aria-hidden="true" className="mx-1 h-6 w-px bg-border" /> : null}
            <TestChatLinks graph={graph} version={summary.version} tinted={live} />
          </>
        ) : null}
      </div>
      <EngineeringDetails graphId={graphId} summary={summary} />
    </Row>
  )
}

/** "Test chat", and for the live root version "As a customer today" (as the builder's compact chat button did). */
function TestChatLinks({
  graph,
  version,
  tinted,
}: {
  graph: GraphOverview
  version: number
  /** On the live version's green card: hover in green, not grey. */
  tinted: boolean
}) {
  const isActive = graph.kind === "ROOT" && version === graph.active
  const tryLink = cn(
    buttonVariants({ variant: "ghost", size: "sm" }),
    "text-text",
    tinted && "hover:bg-success/10",
  )

  return (
    <span className="flex flex-wrap items-center gap-1" data-testid="chat-with">
      <Link
        to={previewChatPath({ kind: "version", graphId: graph.graph_id, version })}
        title="A test chat on test systems: nothing reaches real customers or real systems."
        className={tryLink}
      >
        <ChatCircleTextIcon aria-hidden="true" />
        Test chat
      </Link>
      {isActive ? (
        <Link
          to={routes.chat(ORCHESTRATOR)}
          title="Chat as a customer would today: only live workflows answer, on the real systems."
          className={tryLink}
        >
          <UserIcon aria-hidden="true" />
          As a customer today
        </Link>
      ) : null}
    </span>
  )
}

/** The ref, author, checksum and open conversations, folded away for engineers. */
function EngineeringDetails({ graphId, summary }: { graphId: string; summary: VersionSummary }) {
  return (
    <details className="group/eng text-xs leading-xs text-text-tertiary">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded-xs hover:text-text-secondary [&::-webkit-details-marker]:hidden">
        <CaretRightIcon
          aria-hidden="true"
          className="size-2.5 transition-transform duration-120 ease-out group-open/eng:rotate-90"
        />
        Engineering details
      </summary>
      <EngineeringFacts graphId={graphId} summary={summary} />
    </details>
  )
}

function EngineeringFacts({ graphId, summary }: { graphId: string; summary: VersionSummary }) {
  const detail = useVersions(graphId, [summary.version])[0]?.data
  const usage = useVersionUsage(graphId, summary.version)

  return (
    <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 rounded-md border border-border bg-gray-25 px-3 py-2 text-left text-gray-700">
      <dt className="text-text-tertiary">ref</dt>
      <dd>
        <code className="font-mono">
          {graphId}@{summary.version}
        </code>{" "}
        ({summary.status})
      </dd>
      <dt className="text-text-tertiary">published by</dt>
      <dd>{summary.published_by}</dd>
      <dt className="text-text-tertiary">checksum</dt>
      <dd>
        {detail ? (
          <code className="font-mono" title={detail.checksum}>
            {detail.checksum.slice(0, 12)}
          </code>
        ) : (
          "…"
        )}
      </dd>
      <dt className="text-text-tertiary">open traversals</dt>
      <dd data-testid="usage">{usage.data ? usage.data.open_traversals : "…"}</dd>
    </dl>
  )
}

/** The workflows that use a subgraph version (its callers), by title, live ones marked. */
function UsedBy({ graphId, version }: { graphId: string; version: number }) {
  const callers = useVersionCallers({ graphId, version })
  const graphs = useGraphs()

  if (!callers.data) return null

  const { callers: stored, drafts } = callers.data

  if (stored.length === 0 && drafts.length === 0)
    return <span className="text-text-tertiary">Not used by any workflow yet.</span>

  const titles = graphs.data ?? []

  return (
    <span data-testid="callers">
      Used by:{" "}
      {stored.map((c, i) => (
        <span key={c.ref}>
          {i > 0 ? ", " : ""}
          <Link to={routes.version(c.graph_id, c.version)} className={textLink}>
            {graphTitle(titles, c.graph_id)}
          </Link>
          {c.is_active ? " (live)" : ` (version ${c.version})`}
        </span>
      ))}
      {drafts.map((d, i) => (
        <span key={`${d.graph_id}-draft`}>
          {stored.length + i > 0 ? ", " : ""}
          <Link to={routes.draft(d.graph_id)} className={textLink}>
            {graphTitle(titles, d.graph_id)}
          </Link>{" "}
          (a draft)
        </span>
      ))}
    </span>
  )
}

/** Take the workflow offline: nothing is deleted; refreshes what the call changes. */
function useTakeOffline(graphId: string) {
  const api = useApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: () => unwrap(api.deactivate(graphId)),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.graphs })
      void client.invalidateQueries({ queryKey: queryKeys.events(graphId) })
      void client.invalidateQueries({ queryKey: queryKeys.catalog })
    },
  })
}
