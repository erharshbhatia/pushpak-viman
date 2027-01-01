/**
 * One message of the test conversation: the customer's (right) or the engine's (left) text, its
 * choices (buttons when they fit, a labelled list otherwise; tapping one sends its payload as
 * `button`), and its link card.
 */
import { Fragment } from "react"

import { menuStartWords } from "@/entities/flow"
import { cn } from "@/shared/lib/cn"
import { textKeys } from "@/shared/lib/text-keys"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"

import type { ChatLinkCard, ChatMessage } from "../api/chat"
import { time } from "../lib/clock-time"
import type { PendingTurn } from "../model/feed"

/** Up to this many choices show as buttons; more as a list under `list_label` (as channels do). */
const MAX_BUTTONS = 3
const URL_RE = /(https?:\/\/[^\s]+)/g

const bubble =
  "w-fit max-w-full rounded-[14px] px-3.5 py-2.5 text-base leading-sm break-words whitespace-pre-wrap"

/** The customer's bubble (right, cobalt) or the bot's (left, white with a border). */
const BUBBLE_LOOK = {
  in: "rounded-br-[4px] bg-primary text-white [&_a]:text-white [&_a]:underline",
  out: "rounded-bl-[4px] border border-border bg-surface text-text [&_a]:text-primary [&_a]:underline",
} as const satisfies Record<ChatMessage["direction"], string>

const stamp = "px-1 text-[11px] leading-[14px] text-text-tertiary"

/** One message of the conversation, with its choices and link card. */
export function MessageView({
  message,
  canChoose,
  onChoose,
}: {
  message: ChatMessage
  canChoose: boolean
  onChoose: (payload: string, label: string) => void
}) {
  const inbound = message.direction === "in"
  const choices = message.choices ?? []
  const asList = choices.length > MAX_BUTTONS
  const menuWords = inbound ? menuStartWords(message.text) : null

  return (
    <div
      className={cn(
        "flex max-w-[75%] flex-col gap-1.5",
        inbound ? "items-end self-end" : "items-start self-start",
      )}
      data-testid={inbound ? "chat-in" : "chat-out"}
    >
      <div className={cn(bubble, BUBBLE_LOOK[inbound ? "in" : "out"])}>
        {/* A test chat starts a menu workflow with the menu's own choice: shown in words. */}
        {menuWords ? (
          <span title={message.text ?? undefined}>{menuWords}</span>
        ) : (
          <Linkified text={message.text ?? message.button ?? ""} />
        )}
      </div>
      {choices.length > 0 && (
        <fieldset
          className={cn("flex gap-1.5", asList ? "flex-col items-stretch" : "flex-wrap")}
          aria-label="Choices"
        >
          {asList && (
            <div className="text-xs leading-xs text-text-tertiary">
              {message.list_label ?? "Options"}
            </div>
          )}
          {choices.map((choice) => (
            <button
              key={choice.payload}
              type="button"
              className={cn(
                "flex flex-col border border-primary-border bg-primary-subtle px-3.5 py-1.5 text-left text-sm leading-[18px] font-medium text-primary-hover hover:border-primary disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:border-primary-border",
                asList ? "rounded-md" : "rounded-full",
              )}
              disabled={!canChoose}
              title={choice.description ?? undefined}
              onClick={() => onChoose(choice.payload, choice.label)}
            >
              {choice.label}
              {choice.description && (
                <span className="text-xs leading-xs font-regular text-text-tertiary">
                  {choice.description}
                </span>
              )}
            </button>
          ))}
        </fieldset>
      )}
      {message.link && <LinkCardView link={message.link} />}
      <div className={stamp}>{time(message.at)}</div>
    </div>
  )
}

/** A sent turn on its way, or failed with a retry. */
export function PendingView({
  turn,
  onRetry,
}: {
  turn: PendingTurn
  onRetry: (turn: PendingTurn) => void
}) {
  return (
    <div
      className="flex max-w-[75%] flex-col items-end gap-1.5 self-end"
      data-testid="chat-pending"
      data-status={turn.status}
    >
      <div
        className={cn(
          bubble,
          BUBBLE_LOOK.in,
          turn.status === "sending"
            ? "opacity-60"
            : "bg-danger-bg text-danger-text ring-1 ring-danger",
        )}
      >
        {turn.shown}
      </div>
      {turn.status === "sending" ? (
        <div className={stamp}>sending…</div>
      ) : (
        <div className="flex flex-col items-end gap-1.5">
          {turn.error && <ErrorAlert error={turn.error} title="Not sent" />}
          <Button variant="outline" size="sm" onClick={() => onRetry(turn)}>
            Retry (same message id)
          </Button>
        </div>
      )}
    </div>
  )
}

function LinkCardView({ link }: { link: ChatLinkCard }) {
  return (
    <a
      className="flex max-w-full flex-col gap-0.5 rounded-md border border-border bg-surface px-3 py-2 text-text no-underline hover:border-primary-border"
      href={/^https?:\/\//i.test(link.url) ? link.url : undefined}
      target="_blank"
      rel="noopener noreferrer"
      data-testid="chat-link"
    >
      <span className="text-sm leading-sm font-semibold">{link.title}</span>
      {link.description && (
        <span className="text-xs leading-xs text-text-tertiary">{link.description}</span>
      )}
      <span className="text-xs leading-xs break-all text-text-tertiary">{link.url}</span>
    </a>
  )
}

function Linkified({ text }: { text: string }) {
  return (
    <>
      {textKeys(text.split(URL_RE), (part) => part).map(([key, part], i) =>
        i % 2 === 1 ? (
          <a key={key} href={part} target="_blank" rel="noopener noreferrer">
            {part}
          </a>
        ) : (
          <Fragment key={key}>{part}</Fragment>
        ),
      )}
    </>
  )
}
