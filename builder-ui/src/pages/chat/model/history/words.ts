/** A stored chat in words: its status, language, last message, and the days of its transcript. */
import { channelLabel, menuStartWords, outcomeLabel, shortDate } from "@/entities/flow"
import { STATUS_WORDS } from "@/entities/scenario"
import { lookup } from "@/shared/lib/guards"
import { languageLabel } from "@/shared/lib/languages"

import type { ChatStatus, ConversationRow, SavedChat, WorkflowRun } from "../../api/chat"

export const STATUS_LOOK = {
  open: { label: "Open", tone: "success" },
  with_person: { label: "With a person", tone: "warning" },
  closed: { label: "Closed", tone: "muted" },
} as const satisfies Record<ChatStatus, { label: string; tone: string }>

export function languageWords(language: string | null): string {
  return language ? languageLabel(language) : "Not known yet"
}

/** What the customer last typed; a menu's own code reads in words. */
export function lastMessageWords(row: ConversationRow): string | null {
  const text = row.last_customer_text

  return menuStartWords(text) ?? text
}

export function messageCount(count: number): string {
  return `${count} ${count === 1 ? "message" : "messages"}`
}

/** How a workflow's run stands: `finished: restarted`, `waiting for the customer to answer`. */
export function runWords(run: WorkflowRun): string {
  const status = lookup(STATUS_WORDS, run.status) ?? run.status

  return run.outcome ? `${status}: ${outcomeLabel(run.outcome)}` : status
}

/** The facts of a stored chat, as its page and its download list them. */
export function factsOf(row: ConversationRow): [name: string, value: string][] {
  return [
    ["Contact", row.contact],
    ["Channel", channelLabel(row.channel)],
    ["Language", languageWords(row.language)],
    ["Status", STATUS_LOOK[row.status].label],
    ["Messages", String(row.messages)],
    ["Started", shortDate(row.started_at)],
    ["Last activity", shortDate(row.last_activity_at)],
    ...(row.closed_at ? ([["Closed", shortDate(row.closed_at)]] satisfies [string, string][]) : []),
  ]
}

interface BehindInput {
  saved: SavedChat
  /** The messages the chat holds now. */
  messages: number
}

/** Whether the chat went on after its last save: its link shows it only up to then. */
export function isBehind({ saved, messages }: BehindInput): boolean {
  return messages > saved.messages
}

/** `Thursday, 31 December 2026`: the line above a day's first message. */
export function dayWords(iso: string): string {
  const date = new Date(iso)

  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleDateString(undefined, {
        weekday: "long",
        day: "numeric",
        month: "long",
        year: "numeric",
      })
}

/** Ids of the messages that are the first of their day, when the chat spans more than one. */
export function dayStarts(messages: readonly { id: string; at: string }[]): ReadonlySet<string> {
  const starts = messages.filter(
    (message, i) => i === 0 || dayWords(message.at) !== dayWords(messages[i - 1]?.at ?? ""),
  )

  return new Set(starts.length > 1 ? starts.map((message) => message.id) : [])
}
