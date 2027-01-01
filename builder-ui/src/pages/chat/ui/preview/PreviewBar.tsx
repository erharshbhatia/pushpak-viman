/**
 * The running test chat at a glance: what it tries
 * (the workflow's title: your latest saved changes, or a version), that nothing reaches real
 * customers, the test time and the customer, described. Revisions, refs, the harness, turns
 * left, model calls and the expiry sit under "Engineering details".
 *
 * A draft with errors still runs: its `draft_errors` show as a plain warning, each
 * problem in the words the validation panel uses; the chat stops cleanly if it reaches one.
 *
 * When the draft was saved again: "Your draft changed — Replay this chat on the new version",
 * which starts a new test chat on the latest saved draft and re-sends the same customer turns,
 * updates and clock jumps; "Start over" starts it without them.
 */
import type { ReactNode } from "react"
import { Link } from "react-router-dom"

import {
  parseTargetRef,
  graphTitleFor as graphTitle,
  plainDiagnostic,
  type NodeNames,
} from "@/entities/flow"
import { customerText, type DescribedCustomer } from "@/entities/scenario"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type { GraphOverview, PreviewSession } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import { textKeys } from "@/shared/lib/text-keys"
import { Badge } from "@/shared/ui/badge"
import { Button } from "@/shared/ui/button"

import { canvasPath } from "../../model/graph-links"
import { previewSessionLabel } from "../../model/preview-target"
import { CONNECTED_NOTICE, isConnected } from "../../model/test-chat-mode"
import { timeLeft } from "../../model/time-words"
import { code, facts, foldSummary, muted, note } from "../chat-look"

/** What the running test chat tries, how, and with whom, with its details and draft warnings. */
export function PreviewBar({
  session,
  graphs,
  customer,
  now,
  restarting,
  canReplay,
  onReplay,
  onRestart,
  names,
  actions,
}: {
  session: PreviewSession
  graphs: readonly GraphOverview[]
  /** The described customer the world started with (null: the engine's default test customer). */
  customer: DescribedCustomer | null
  now: number
  restarting: boolean
  /** Whether there is anything to replay (customer turns, updates, clock jumps). */
  canReplay: boolean
  /** A new test chat on the latest saved draft, re-sending what was done here. */
  onReplay: () => void
  /** A new test chat on the latest saved draft, from the start. */
  onRestart: () => void
  /** The tried workflow's nodes by name: problems name steps as their cards do. */
  names?: NodeNames
  /** The conversation's own buttons, at the head's right (Start again, its state). */
  actions?: ReactNode
}) {
  const { target, world } = session
  const connected = isConnected(session)
  const replayAllowed = canReplay && !connected
  const link = parseTargetRef(target.target_ref)
  const title = graphTitle(graphs, target.graph_id)
  const what = whatItRuns(session)
  const draftErrors = session.draft_errors ?? []

  return (
    <div className="flex flex-col gap-2 px-4 pt-3 pb-3" data-testid="preview-bar">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm leading-[18px]">
          <Badge variant={connected ? "warning" : "success"}>
            {connected ? "Connected backend test" : "Test chat"}
          </Badge>
          <strong
            className="text-base leading-sm font-semibold text-text [&_a]:text-primary [&_a:hover]:underline"
            data-testid="preview-title"
          >
            {link ? <Link to={canvasPath(link)}>{title}</Link> : title}
          </strong>
          <span className="flex items-center gap-1.5 text-text-tertiary">
            <span>
              <span className="text-text-secondary">({what})</span> ·{" "}
              {connected ? "real backend calls" : "nothing reaches real customers"}
            </span>
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.tasks, anchor: "try" })}
              label="test chats"
              testId="help-test-chat"
            />
          </span>
        </div>
        {actions}
      </div>
      {connected && (
        <output className={note.warning} data-testid="connected-test-notice">
          {CONNECTED_NOTICE}
        </output>
      )}
      <div className="flex flex-wrap items-start gap-x-4 gap-y-1 text-sm leading-[18px]">
        <dl
          className="flex flex-wrap gap-x-4 gap-y-1 [&_dd]:text-text [&_dt]:text-text-tertiary"
          data-testid="preview-facts"
        >
          <div className="flex gap-1.5">
            <dt>Customer</dt>
            <dd data-testid="preview-customer">{customerWords(connected, customer)}</dd>
          </div>
          <div className="flex gap-1.5">
            <dt>{connected ? "Current time" : "Test time"}</dt>
            <dd data-testid="preview-clock">{new Date(world.clock_at).toLocaleString()}</dd>
          </div>
        </dl>
        <details className="open:basis-full" data-testid="preview-details">
          <summary className={cn(foldSummary, "text-sm leading-[18px]")}>
            Engineering details
          </summary>
          <div className="mt-2 flex flex-col gap-2 rounded-md border border-border bg-gray-25 px-3 py-2.5">
            <dl className={facts}>
              <dt>runs</dt>
              <dd>
                {previewSessionLabel(session)} as{" "}
                <code className={code} data-testid="preview-installed-as">
                  {session.installed_as}
                </code>
                {world.harness ? (
                  <>
                    {" "}
                    through the harness root <code className={code}>{world.harness}</code>
                  </>
                ) : null}
                {world.via ? (
                  <>
                    {" "}
                    via <code className={code}>{world.via}</code>
                  </>
                ) : null}
              </dd>
              <dt>channel</dt>
              <dd>{world.channel}</dd>
              <dt>customer key</dt>
              <dd>
                <code className={code}>{world.user_key}</code>
                {world.fixture ? <span className={muted}> ({world.fixture})</span> : null}
              </dd>
              <dt>turns left</dt>
              <dd data-testid="preview-turns-left">{session.turns_left}</dd>
              <dt>model calls</dt>
              <dd>{session.model_calls}</dd>
              <dt>ends</dt>
              <dd title={session.expires_at}>{timeLeft(session.expires_at, now)} if idle</dd>
              <dt>preview</dt>
              <dd>
                <code className={code}>{session.preview_id}</code>
              </dd>
            </dl>
            {session.notes.length > 0 && (
              <ul
                className="list-disc pl-4 text-xs leading-xs text-text-secondary"
                data-testid="preview-notes"
              >
                {session.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
          </div>
        </details>
      </div>
      {draftErrors.length > 0 && (
        <div className={note.warning} role="alert" data-testid="preview-draft-errors">
          <strong className="font-semibold">
            This draft has{" "}
            {draftErrors.length === 1 ? "a problem" : `${draftErrors.length} problems`}. You can
            still try it: the chat stops if it reaches one.
          </strong>
          <ul className="mt-1 list-disc pl-4">
            {textKeys(draftErrors, (d) => `${d.code}-${d.yaml_path}`).map(([key, d]) => (
              <li key={key}>{plainDiagnostic({ d, source: null, names }).sentence}</li>
            ))}
          </ul>
        </div>
      )}
      {target.retired && (
        <output className={note.warning} data-testid="preview-retired">
          This version is retired. The test chat runs a copy of it; the version stays retired.
        </output>
      )}
      {session.stale && (
        <div
          className={cn(note.warning, "flex flex-wrap items-center gap-2")}
          role="alert"
          data-testid="preview-stale"
        >
          {session.current_revision !== null ? (
            <>
              <span>Your draft changed —</span>
              <Button
                size="sm"
                disabled={restarting}
                onClick={replayAllowed ? onReplay : onRestart}
              >
                {restartLabel({ restarting, replay: replayAllowed })}
              </Button>
              {replayAllowed && (
                <Button variant="outline" size="sm" disabled={restarting} onClick={onRestart}>
                  Start over on the new version
                </Button>
              )}
              <span className="text-text-secondary">
                Until then this chat keeps the version it started with.
              </span>
            </>
          ) : (
            <>
              The draft was published or discarded. This test chat keeps the copy it started with.
            </>
          )}
        </div>
      )}
    </div>
  )
}

/** What the chat runs: a version, or the draft's changes as they are or as they were. */
function whatItRuns(session: PreviewSession): string {
  const { target } = session

  if (target.kind !== "draft") return `version ${target.version ?? "?"}`

  // A stale chat runs the changes as they were when it started.
  return session.stale ? "an earlier version of your changes" : "your latest saved changes"
}

/** Who the customer is: the connected channel's identity, the described one, or the default. */
function customerWords(connected: boolean, customer: DescribedCustomer | null): string {
  if (connected) return "The connected channel identity"

  return customer ? customerText(customer) : "The default test customer"
}

interface RestartLabelInput {
  restarting: boolean
  replay: boolean
}

/** The stale chat's main button: starting, replay on the new version, or try it. */
function restartLabel({ restarting, replay }: RestartLabelInput): string {
  if (restarting) return "Starting…"

  return replay ? "Replay this chat on the new version" : "Try the new version"
}
