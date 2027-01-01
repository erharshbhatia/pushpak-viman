/**
 * A test chat with a version or the draft. Without a preview yet
 * it shows the setup (and the open test chats to continue); with one (`?preview=<id>` in the
 * URL, so a reload resumes it) the bar, the controls that follow what the chat waits for, the
 * chat with its plain status and closing row, the trace, and the "what happened" drawer.
 *
 * Everything the author does as the customer or the world is recorded (`recording.ts`): it is
 * what "Replay this chat on the new version" re-sends after an edit, and what "Save as test"
 * turns into a scenario.
 *
 * Leaving the page keeps the preview alive (it ends when idle for its TTL, on "Close test chat",
 * or when engine-api restarts); the setup lists it to continue.
 */
import { useCallback, useMemo, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"

import {
  parseTargetRef,
  graphTitleFor as graphTitle,
  nodeName,
  storyNodeNameIn as nodeNameIn,
  useNodeVocabulary,
  useSpecNodeNames,
} from "@/entities/flow"
import {
  usePreviewOptions,
  customerOfWorld,
  describedCustomers,
  forgetRecording,
  saveRecording,
  recordedStartOf,
  type RecordedAction,
} from "@/entities/scenario"
import { useApi } from "@/shared/api/builder/api-context"
import type {
  GraphOverview,
  PreviewCreate,
  PreviewFeed,
  PreviewOptions,
  PreviewSession,
  PreviewStarted,
} from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import { useNow } from "@/shared/hooks/use-now"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { useChatApi } from "../../api/chat-api"
import {
  isGone,
  useCloseOldestPreview,
  useCreatePreview,
  useEndPreview,
  useNodeHome,
  usePreviewSession,
  useSessionWriter,
  useTargetSpec,
} from "../../api/preview-queries"
import { transportFor } from "../../api/transport"
import { sourceLabelOf, statusText } from "../../model/chat-status-words"
import type { TraceRow } from "../../model/conversation-trace"
import { canvasPath } from "../../model/graph-links"
import { apiTarget, type PreviewChatTarget } from "../../model/preview-target"
import { replayActions } from "../../model/replay"
import { canReplaySession, isConnected } from "../../model/test-chat-mode"
import type { ChatLoop } from "../../model/use-chat-loop"
import type { ChatSession } from "../../model/use-chat-session"
import { usePreviewRecording } from "../../model/use-preview-recording"
import { card, link as linkClass, muted, note } from "../chat-look"
import { ChatPanel } from "../ChatPanel"
import { ChatEnd, ChatLoopProvider, PlaceLine, useSharedChatLoop } from "./ChatStatus"
import { PreviewBar } from "./PreviewBar"
import { PreviewControls } from "./PreviewControls"
import { PreviewRefusal, PreviewsNotConfigured } from "./PreviewRefusal"
import { PreviewSetup } from "./PreviewSetup"
import { RunQuickView } from "./RunQuickView"
import { SaveAsTest } from "./SaveAsTest"
import type { SetupDefaults } from "./SetupForm"
import { TraversalDrawer } from "./TraversalDrawer"

/** Where the test chat page is: the target tried, and the preview shown (null: the setup). */
export interface PreviewPlace {
  target: PreviewChatTarget
  previewId: string | null
}

/** How a preview started here: its first feed and its request (restarts). */
interface Started {
  initial: PreviewFeed
  request: PreviewCreate
}

interface OnStartedInput {
  result: PreviewStarted
  request: PreviewCreate
  actions?: readonly RecordedAction[]
}

/** A test chat with a version or the draft: the setup until a preview runs, then the running chat. */
export function PreviewChat({
  target,
  graphs,
  previewId,
  autostart,
  onPlace,
}: {
  target: PreviewChatTarget
  graphs: readonly GraphOverview[]
  /** The preview to show (from the URL), or null for the setup. */
  previewId: string | null
  /** Start a preview with the defaults at once ("Chat with this"). */
  autostart: boolean
  /** Move to another preview, or back to the setup (null); replaces the URL. */
  onPlace: (place: PreviewPlace) => void
}) {
  const options = usePreviewOptions()
  const [started, setStarted] = useState<ReadonlyMap<string, Started>>(() => new Map())
  const [defaults, setDefaults] = useState<SetupDefaults | undefined>(undefined)
  /** What the last closed test chat came to, shown above the setup. */
  const [closed, setClosed] = useState<string | null>(null)

  if (options.isError)
    return <PreviewRefusal error={options.error} title="Could not read the test chat options" />

  if (options.isPending)
    return <p className="text-sm leading-sm text-text-secondary">Getting the test chat ready…</p>

  if (!options.data.configured && !options.data.connected_configured)
    return <PreviewsNotConfigured />

  const onStarted = ({ result, request, actions = [] }: OnStartedInput) => {
    const { preview_id, conversation_id, cursor, messages } = result

    if (isConnected(result.session) || isConnected(request)) forgetRecording(preview_id)
    else saveRecording(preview_id, { start: recordedStartOf(request), actions: [...actions] })

    setStarted((before) =>
      new Map(before).set(preview_id, { initial: { conversation_id, cursor, messages }, request }),
    )
    onPlace({ target, previewId: preview_id })
  }

  if (!previewId)
    return (
      <>
        {closed && (
          <output
            className={cn(note.info, "flex w-full items-start gap-2")}
            data-testid="preview-closed-summary"
          >
            <span className="flex-1">{closed}</span>
            <Button variant="link" size="sm" onClick={() => setClosed(null)}>
              Dismiss
            </Button>
          </output>
        )}
        <PreviewSetup
          target={target}
          graphs={graphs}
          options={options.data}
          autostart={autostart}
          defaults={defaults}
          onStarted={(result, request) => {
            setClosed(null)
            onStarted({ result, request })
          }}
          onResume={(id, of) => onPlace({ target: of, previewId: id })}
        />
      </>
    )

  const known = started.get(previewId)

  return (
    <PreviewRunning
      key={previewId}
      previewId={previewId}
      target={target}
      graphs={graphs}
      options={options.data}
      initial={known?.initial}
      request={known?.request}
      onStarted={onStarted}
      onLeave={(next, summary) => {
        setDefaults(next)
        setClosed(summary ?? null)
        onPlace({ target, previewId: null })
      }}
    />
  )
}

/** The setup's settings to carry from a running chat into "Try another customer". */
function settingsOf(s: PreviewSession | null): SetupDefaults | undefined {
  if (!s) return undefined

  return {
    channel: s.world.channel,
    fixture: s.world.fixture,
    userKey: s.world.fixture ? s.world.user_key : null,
  }
}

interface ResumedRequestInput {
  target: PreviewChatTarget
  data: PreviewSession
  intent: string | null
}

/** The request a resumed chat (no request of its own here) restarts with: its world, and its start. */
function resumedRequest({ target, data, intent }: ResumedRequestInput): PreviewCreate {
  const body: PreviewCreate = { target: apiTarget(target), channel: data.world.channel }

  if (data.world.fixture) {
    body.fixture = data.world.fixture
    body.user_key = data.world.user_key
  }

  if (intent) body.start = { intent }

  return body
}

function PreviewRunning({
  previewId,
  target,
  graphs,
  options,
  initial,
  request,
  onStarted,
  onLeave,
}: {
  previewId: string
  target: PreviewChatTarget
  graphs: readonly GraphOverview[]
  options: PreviewOptions
  initial: PreviewFeed | undefined
  request: PreviewCreate | undefined
  onStarted: (input: OnStartedInput) => void
  onLeave: (defaults?: SetupDefaults, summary?: string) => void
}) {
  const api = useApi()
  const chat = useChatApi()
  const session = usePreviewSession(previewId)
  const writeSession = useSessionWriter()
  const create = useCreatePreview()
  const end = useEndPreview()
  const closeOldest = useCloseOldestPreview()
  const spec = useTargetSpec(target)
  const [traversal, setTraversal] = useState<string | null>(null)
  const [replaying, setReplaying] = useState(false)
  const [replayNote, setReplayNote] = useState<string | null>(null)
  const now = useNow(15_000)
  const connected = isConnected(request) || isConnected(session.data)
  const canRecord = !connected && (request !== undefined || session.data !== undefined)
  const { recording, record, onSent, onNewConversation } = usePreviewRecording({
    previewId,
    request,
    canRecord,
  })
  // The target the preview runs: fixed for its life (this view is keyed by the preview id).
  const [previewTarget] = useState(target)
  // One transport per preview (`initial` is fixed for it): the session's effects must not
  // restart on every render.
  const lookup = useMemo(
    () =>
      transportFor(previewTarget, {
        chat,
        preview: { api, previewId, initial, onSession: writeSession },
      }),
    [previewTarget, previewId, initial, chat, api, writeSession],
  )
  const data = session.data ?? null
  const harness = data?.world.harness ?? null
  const targetRef = data?.target.target_ref ?? null
  const graphLink = useCallback(
    (row: TraceRow) => (
      <RefLink row={row} harness={harness} targetRef={targetRef} graphs={graphs} spec={spec} />
    ),
    [harness, targetRef, graphs, spec],
  )
  const customers = useMemo(() => describedCustomers(options, spec ?? {}), [options, spec])
  const names = useSpecNodeNames(spec)
  const sourceLabel = sourceLabelOf(options.event_sources)

  if (isGone(session.error))
    return (
      <output
        className={cn(card, "flex max-w-[720px] flex-col items-start gap-2 px-6 py-5")}
        data-testid="preview-gone"
      >
        <h2 className="text-md leading-md font-semibold text-text">This test chat has ended</h2>
        <p className="text-sm leading-sm text-text-secondary">
          It was closed, it ended after being idle, or the server restarted. Nothing of it was kept.
        </p>
        <Button className="mt-1" onClick={() => onLeave()}>
          Start a new test chat
        </Button>
      </output>
    )

  /** A new preview of the same target on the latest saved draft; `replay` re-sends what was done here. */
  const restart = (replay: boolean) => {
    if (!data) return

    if (replay && !canReplaySession(data)) return

    // A resumed subgraph preview's inputs are not known here: set them again in the setup.
    if (!request && (data.world.harness || isConnected(data))) {
      end.mutate(previewId)

      return onLeave(settingsOf(data))
    }

    const base = request ?? resumedRequest({ target, data, intent: recording.start.intent })
    const body: PreviewCreate = {
      ...base,
      mode: data.mode ?? "preview",
      target: apiTarget(target, data.current_revision),
    }

    setReplayNote(null)
    const begin = async (created: PreviewStarted) => {
      let started = created
      let actions: readonly RecordedAction[] = []

      if (replay && recording.actions.length > 0) {
        setReplaying(true)
        const { conversation_id, cursor, messages } = created
        const result = await replayActions({
          api,
          previewId: created.preview_id,
          initial: { conversation_id, cursor, messages },
          actions: recording.actions,
        })

        setReplaying(false)
        started = { ...created, ...result.feed }
        actions = recording.actions.slice(0, result.done)

        if (result.stopped) setReplayNote(result.stopped)
      }

      end.mutate(previewId)
      onStarted({ result: started, request: body, actions })
    }
    // At the server's limit of open test chats, make room instead of failing: close the oldest
    // other chat, else this stale one (its recording is kept here).
    const attempt = async () => {
      try {
        return await create.mutateAsync(body)
      } catch (error) {
        if (!isApiError(error) || error.code !== "PREVIEW_LIMIT") throw error

        const closedOther = await closeOldest(previewId)

        if (!closedOther) await api.endPreview(previewId)

        return create.mutateAsync(body)
      }
    }

    void attempt().then(
      (created) => begin(created),
      () => undefined, // shown by `create.isError`
    )
  }

  // A test is kept with the workflow's changes (its draft), whichever version this chat runs.
  const canSave = data !== null && !isConnected(data)
  const hasDraft =
    target.kind === "draft" ||
    graphs.some((g) => g.graph_id === target.graphId && g.draft_revision !== null)

  const bar = (actions?: ReactNode) =>
    data ? (
      <PreviewBar
        session={data}
        graphs={graphs}
        customer={customerOfWorld(customers, data.world)}
        now={now}
        restarting={create.isPending || replaying}
        canReplay={canReplaySession(data) && recording.actions.length > 0}
        onReplay={() => restart(true)}
        onRestart={() => restart(false)}
        names={names}
        actions={actions}
      />
    ) : null

  return (
    <div className="flex flex-col gap-4">
      {!data && session.isError ? (
        <PreviewRefusal error={session.error} title="Could not read the test chat" />
      ) : null}
      {!data && !session.isError ? (
        <p className="text-sm leading-sm text-text-secondary">Reading the test chat…</p>
      ) : null}
      {lookup.ok ? null : bar()}
      {replayNote && (
        <output className={note.warning} data-testid="replay-note">
          {replayNote}
        </output>
      )}
      {create.isError && (
        <PreviewRefusal error={create.error} title="The test chat did not start again" />
      )}
      {end.isError && <PreviewRefusal error={end.error} title="Could not close the test chat" />}
      {lookup.ok ? (
        <div className="flex flex-col items-start gap-4 xl:flex-row">
          <div className="w-full min-w-0 flex-1">
            <ChatPanel
              transport={lookup.transport}
              userKey={previewId}
              graphs={graphs}
              autoOpen
              graphLink={graphLink}
              onTraversal={setTraversal}
              onSent={onSent}
              onNewConversation={onNewConversation}
              renderWrapper={(conversation, panel) => (
                <ChatLoopProvider
                  previewId={previewId}
                  session={data}
                  messages={conversation.feed.messages}
                  spec={spec}
                  graphs={graphs}
                >
                  {panel}
                </ChatLoopProvider>
              )}
              renderAside={() => <LoopGraph previewId={previewId} session={data} spec={spec} />}
              renderPlaceLine={() => <LoopPlace sourceLabel={sourceLabel} />}
              renderFooter={() => <LoopEnd />}
              renderTop={(conversation, toolbar) => (
                <div className={card}>
                  {bar(toolbar) ?? <div className="flex justify-end px-4 py-3">{toolbar}</div>}
                  <LoopControls
                    previewId={previewId}
                    session={data}
                    conversation={conversation}
                    spec={spec}
                    options={options}
                    sourceLabel={sourceLabel}
                    onRecord={record}
                    ending={end.isPending}
                    onEnd={(summary) =>
                      end.mutate(previewId, {
                        onSuccess: () => onLeave(settingsOf(data), summary),
                      })
                    }
                    onNewSettings={() => {
                      end.mutate(previewId)
                      onLeave(settingsOf(data))
                    }}
                    renderSaveAsTest={
                      canSave
                        ? (messages, report) => (
                            <SaveAsTest
                              graphId={target.graphId}
                              version={target.kind === "version" ? target.version : null}
                              hasDraft={hasDraft}
                              names={names}
                              session={data}
                              recording={recording}
                              messages={messages}
                              report={report}
                            />
                          )
                        : null
                    }
                  />
                </div>
              )}
            />
          </div>
          {traversal && (
            <TraversalDrawer
              previewId={previewId}
              traversalId={traversal}
              session={data}
              graphs={graphs}
              spec={spec}
              onClose={() => setTraversal(null)}
            />
          )}
        </div>
      ) : (
        <p className={note.warning}>{lookup.reason}</p>
      )}
    </div>
  )
}

interface LoopProps {
  previewId: string
  session: PreviewSession | null
  conversation: ChatSession
  spec: JsonObject | null
}

function LoopPlace({ sourceLabel }: { sourceLabel: (source: string) => string }) {
  const loop = useSharedChatLoop()

  return <PlaceLine loop={loop} sourceLabel={sourceLabel} />
}

function LoopGraph(props: Omit<LoopProps, "conversation">) {
  const loop = useSharedChatLoop()

  return (
    <RunQuickView
      previewId={props.previewId}
      session={props.session}
      spec={props.spec}
      report={loop.report}
    />
  )
}

function LoopEnd() {
  const loop = useSharedChatLoop()

  return <ChatEnd loop={loop} />
}

function LoopControls({
  options,
  sourceLabel,
  onRecord,
  ending,
  onEnd,
  onNewSettings,
  renderSaveAsTest,
  ...props
}: LoopProps & {
  options: PreviewOptions
  sourceLabel: (source: string) => string
  onRecord: (action: RecordedAction) => void
  ending: boolean
  onEnd: (summary: string) => void
  onNewSettings: () => void
  renderSaveAsTest:
    | ((messages: ChatSession["feed"]["messages"], report: ChatLoop["report"]) => ReactNode)
    | null
}) {
  const messages = props.conversation.feed.messages
  const loop = useSharedChatLoop()
  const said = messages.filter((m) => m.direction === "in").length
  const summary = `Test chat closed. It ended as: ${statusText(loop.state, sourceLabel)}${loop.refusal ? ` (the system said “${loop.refusal.label}”)` : ""}; the customer sent ${said} ${said === 1 ? "message" : "messages"}.`

  return (
    <PreviewControls
      previewId={props.previewId}
      session={props.session ?? undefined}
      options={options}
      spec={props.spec}
      chat={props.conversation}
      state={loop.state}
      sourceLabel={sourceLabel}
      onRecord={onRecord}
      ending={ending}
      onEnd={() => onEnd(summary)}
      onNewSettings={onNewSettings}
      extra={renderSaveAsTest?.(messages, loop.report)}
    />
  )
}

/**
 * The step a reply came from, by name, linked to the exact version or draft on the canvas
 * (`?focus=`). A reply's `target_ref` names the routed root while its `node_id` may ask from
 * inside a subgraph frame, so the node opens in the graph that holds it (`useNodeHome`).
 */
function RefLink({
  row,
  harness,
  targetRef,
  graphs,
  spec,
}: {
  row: TraceRow
  harness: string | null
  targetRef: string | null
  graphs: readonly GraphOverview[]
  /** The tried workflow's document: its own steps are named as their cards are. */
  spec: JsonObject | null
}) {
  const vocabulary = useNodeVocabulary()
  // The harness root exists only in the world: its replies' nodes are the target subgraph's.
  const link = parseTargetRef(
    harness !== null && row.targetRef === harness ? targetRef : row.targetRef,
  )
  const home = useNodeHome(link, row.nodeId) ?? link

  if (link && home && row.nodeId) {
    const sameGraph = home.graphId === link.graphId

    return (
      <Link
        to={canvasPath(home, row.nodeId)}
        className={linkClass}
        data-testid="trace-graph-link"
        data-node={row.nodeId}
      >
        Open ‘{sameGraph ? nodeNameIn({ spec, id: row.nodeId, vocabulary }) : nodeName(row.nodeId)}’
        {sameGraph ? null : (
          <span className={cn(muted, "font-regular")}>
            {" "}
            (inside {graphTitle(graphs, home.graphId)})
          </span>
        )}
      </Link>
    )
  }

  // A reply with no asking node (an answer, an update): the workflow it came from.
  return link ? (
    <Link to={canvasPath(link)} className={linkClass} data-testid="trace-graph-link">
      Open ‘{graphTitle(graphs, link.graphId)}’
    </Link>
  ) : null
}
