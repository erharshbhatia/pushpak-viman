/**
 * The test world's controls while a test chat runs. They
 * follow what the chat is waiting for:
 * - waiting for a system update: "Simulate an update from <system>" with one button per status,
 *   in plain words; the update goes to the record this chat created (the API's default key),
 *   so no key is ever asked;
 * - otherwise the same simulation sits folded under "Simulate a system update";
 * - "Jump ahead" moves the world's clock by 5 minutes, 1 hour or 1 day;
 * - "Try another customer", "Close test chat" and "Download transcript" (the whole conversation as
 *   JSON; the engine also saves it when the chat closes).
 * Each answers with the conversation's feed, merged into the chat; they drive the mock world,
 * never the engine. Every update and clock jump is recorded (replay, save as test).
 */
import { CaretDownIcon } from "@phosphor-icons/react"
import { useState } from "react"

import type { RecordedAction } from "@/entities/scenario"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { useApi } from "@/shared/api/builder/api-context"
import type { PreviewOptions, PreviewSession } from "@/shared/api/builder/dto"
import type { ApiError } from "@/shared/api/builder/errors"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { Button, buttonVariants } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"

import { useSessionWriter } from "../../api/preview-queries"
import type { ChatState } from "../../model/chat-status"
import { CLOCK_JUMPS } from "../../model/clock-duration"
import { isConnected } from "../../model/test-chat-mode"
import type { ChatSession } from "../../model/use-chat-session"
import { advanceClock, eventChoices, sendMockEvent, sourcesFor } from "../../model/world-controls"
import { error as errorText, small } from "../chat-look"
import { PreviewRefusal } from "./PreviewRefusal"
import { DownloadTranscriptButton } from "./TestChatHistory"

const rowLabel = "text-xs leading-xs font-medium tracking-[0.04em] text-text-tertiary uppercase"

/** Close test chat: the outline button in the danger tone. */
const dangerButton = "border-danger-border text-danger-text hover:bg-danger-bg"

interface SendEventInput {
  eventSource: string
  eventStatus: string
  label: string
}

interface MoveClockInput {
  raw: string
  label: string
}

/** The test world's controls under a running test chat: updates, clock jumps, close and download. */
export function PreviewControls({
  previewId,
  session,
  options,
  spec = null,
  chat,
  state,
  sourceLabel,
  onRecord,
  ending,
  onEnd,
  onNewSettings,
  extra,
}: {
  previewId: string
  session: PreviewSession | undefined
  options: PreviewOptions
  /** The target's spec: which systems it waits on. */
  spec?: JsonObject | null
  chat: ChatSession
  /** What the chat waits for now (the event control follows it). */
  state: ChatState
  sourceLabel: (source: string) => string
  onRecord: (action: RecordedAction) => void
  ending: boolean
  onEnd: () => void
  /** Back to the setup form (customer, start, inputs), closing this test chat. */
  onNewSettings: () => void
  /** More actions next to the close buttons ("Save as test"). */
  extra?: React.ReactNode
}) {
  const api = useApi()
  const writeSession = useSessionWriter()
  // Only the systems this workflow waits on; every one when it waits on none.
  const sources = sourcesFor(options, spec)
  const waitingOn = state.kind === "event" ? state.source : null
  const [source, setSource] = useState(() => sources[0]?.name ?? "")
  const [status, setStatus] = useState(
    () => eventChoices(options, sources[0]?.name ?? "")[0]?.value ?? "",
  )
  const [busy, setBusy] = useState<"event" | "clock" | null>(null)
  const [error, setError] = useState<{ what: string; error: ApiError | string } | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const open = chat.phase === "open"
  const simulate = session !== undefined && !isConnected(session)
  const waitedChoices = waitingOn ? eventChoices(options, waitingOn) : []
  const anyChoices = eventChoices(options, source)

  const sendEvent = async ({ eventSource, eventStatus, label }: SendEventInput) => {
    if (!simulate || !eventSource || !eventStatus) return

    setBusy("event")
    setError(null)
    const result = await sendMockEvent({
      api,
      previewId,
      event: { source: eventSource, status: eventStatus },
      after: chat.cursor(),
    })

    setBusy(null)

    if (!result.ok) return setError({ what: "The update was not sent", error: result.error })

    onRecord({ kind: "event", source: eventSource, status: eventStatus })
    chat.receive(result.data)
    setDone(`Sent the update “${label}” (${sourceLabel(eventSource)}).`)
  }

  const moveClock = async ({ raw, label }: MoveClockInput) => {
    if (!simulate) return

    setBusy("clock")
    setError(null)
    const moved = await advanceClock({ api, previewId, raw, after: chat.cursor() })

    setBusy(null)

    if (!moved.ok) return setError({ what: "The clock did not move", error: moved.error })

    onRecord({ kind: "clock", advance: moved.text })
    chat.receive(moved.feed)

    if (session) writeSession({ ...session, world: { ...session.world, clock_at: moved.clockAt } })

    setDone(`${label} passed: it is now ${new Date(moved.clockAt).toLocaleString()} in the test.`)
  }

  return (
    <div
      className="flex flex-col gap-2 border-t border-border bg-gray-25 px-4 py-2.5"
      data-testid="preview-controls"
      aria-label="Test controls"
    >
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-2">
        {simulate && <span className={rowLabel}>Simulate</span>}
        {simulate && waitingOn && (
          <div
            className="flex flex-wrap items-center gap-1.5 rounded-md border border-primary-border bg-primary-subtle px-2 py-1"
            data-testid="simulate-waiting"
          >
            <span className="text-sm leading-[18px] font-medium text-text">
              Send a system update ({sourceLabel(waitingOn)})
            </span>
            {waitedChoices.length === 0 && (
              <span className="text-sm leading-[18px] text-text-tertiary">
                This system sends no updates in tests.
              </span>
            )}
            {waitedChoices.map((choice) => (
              <Button
                key={choice.value}
                variant="outline"
                size="sm"
                disabled={!open || busy !== null}
                onClick={() =>
                  void sendEvent({
                    eventSource: waitingOn,
                    eventStatus: choice.value,
                    label: choice.label,
                  })
                }
              >
                {choice.label}
              </Button>
            ))}
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.tasks, anchor: "try" })}
              label="simulating updates"
              testId="help-simulate"
            />
          </div>
        )}
        {simulate && !waitingOn && sources.length > 0 && (
          <details className="group open:basis-full" data-testid="simulate-any">
            <summary
              className={cn(
                buttonVariants({ variant: "outline", size: "sm" }),
                "flex w-fit cursor-pointer list-none items-center gap-1.5 [&::-webkit-details-marker]:hidden",
              )}
            >
              Send a system update
              <CaretDownIcon
                aria-hidden="true"
                className="size-3 text-text-tertiary transition-transform duration-120 ease-out group-open:rotate-180"
              />
            </summary>
            <form
              className="mt-2 flex flex-wrap items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                const label = anyChoices.find((c) => c.value === status)?.label ?? status

                void sendEvent({ eventSource: source, eventStatus: status, label })
              }}
            >
              <OptionSelect
                aria-label="Update from"
                value={source}
                className="w-[240px] font-regular"
                options={sources.map((s) => ({ value: s.name, label: sourceLabel(s.name) }))}
                onValueChange={(next) => {
                  setSource(next)
                  setStatus(eventChoices(options, next)[0]?.value ?? "")
                }}
              />
              <OptionSelect
                aria-label="Update"
                value={status}
                className="w-[240px] font-regular"
                options={anyChoices.map((c) => ({ value: c.value, label: c.label }))}
                onValueChange={setStatus}
              />
              <Button
                type="submit"
                size="sm"
                disabled={!open || busy !== null || !source || !status}
              >
                {busy === "event" ? "Sending…" : "Send the update"}
              </Button>
            </form>
          </details>
        )}
        {simulate && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span aria-hidden="true" className="mx-1 h-4.5 w-px bg-border" />
            <span className="text-sm leading-[18px] font-medium text-text-secondary">
              Jump ahead
            </span>
            {CLOCK_JUMPS.map((jump) => (
              <Button
                key={jump.advance}
                variant="outline"
                size="sm"
                disabled={!open || busy !== null}
                onClick={() => void moveClock({ raw: jump.advance, label: jump.label })}
              >
                {jump.label}
              </Button>
            ))}
          </div>
        )}
        <span className="min-w-4 flex-1" />
        <div className="flex flex-wrap items-center justify-end gap-2">
          {simulate && extra}
          <Button variant="outline" size="sm" onClick={onNewSettings} disabled={ending}>
            Try another customer
          </Button>
          <Button
            variant="outline"
            size="sm"
            className={dangerButton}
            onClick={onEnd}
            disabled={ending}
          >
            {ending ? "Closing…" : "Close test chat"}
          </Button>
          <DownloadTranscriptButton
            load={() => api.previewTranscript(previewId)}
            disabled={ending}
          />
        </div>
      </div>
      {done && !error && (
        <output className={cn(small, "block")} data-testid="preview-control-done">
          {done}
        </output>
      )}
      {error && typeof error.error === "string" ? (
        <p className={errorText} role="alert">
          {error.what}: {error.error}
        </p>
      ) : null}
      {error && typeof error.error !== "string" ? (
        <PreviewRefusal error={error.error} title={error.what} />
      ) : null}
    </div>
  )
}
