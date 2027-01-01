/**
 * A chat as a plain text file: its facts, then each message with who sent it and when. The file's
 * name holds the day and the end of the chat's id, never who the chat is with.
 */
import { menuStartWords } from "@/entities/flow"
import type { TextFile } from "@/shared/lib/download"

import type { ChatMessage } from "../../api/chat"

interface TranscriptFileInput {
  conversationId: string
  facts: readonly (readonly [name: string, value: string])[]
  messages: readonly ChatMessage[]
  /** Older messages exist than are given. */
  truncated?: boolean
  now: Date
}

export function transcriptFile({
  conversationId,
  facts,
  messages,
  truncated = false,
  now,
}: TranscriptFileInput): TextFile {
  const lines = [
    "Chat transcript",
    ...facts.map(([name, value]) => `${name}: ${value}`),
    `Downloaded: ${stamp(now)}`,
    "",
  ]

  if (truncated)
    lines.push(`Only the latest ${messages.length} messages; earlier ones are not included.`, "")

  for (const message of messages) lines.push(...messageLines(message))

  return {
    filename: `chat-${day(now)}-${conversationId.replace(/[^A-Za-z0-9]/g, "").slice(-8)}.txt`,
    text: `${lines.join("\n")}\n`,
    type: "text/plain;charset=utf-8",
  }
}

function messageLines(message: ChatMessage): string[] {
  const who = message.direction === "in" ? "Customer" : "Assistant"
  const text = menuStartWords(message.text) ?? message.text ?? message.button ?? ""
  const choices = (message.choices ?? []).map((choice) => choice.label)

  return [
    `[${stamp(new Date(message.at))}] ${who}: ${text}`,
    ...(choices.length > 0 ? [`    Choices: ${choices.join(" | ")}`] : []),
    ...(message.link ? [`    Link: ${message.link.title} ${message.link.url}`] : []),
  ]
}

function pad(n: number): string {
  return String(n).padStart(2, "0")
}

/** `2026-12-31`, local. */
function day(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/** `2026-12-31 14:05:09`, local. */
function stamp(date: Date): string {
  return `${day(date)} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}
