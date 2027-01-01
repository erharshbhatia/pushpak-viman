/**
 * The test chat's state in plain words: the status the conversation line and the
 * closing summary show, a failure reason as the author reads it, and an event source's name.
 * Pure.
 */
import { humanize, outcomeLabel } from "@/entities/flow"
import { unreachable } from "@/shared/lib/unreachable"

import type { ChatState } from "./chat-status"

/** "Waiting for the customer", "Finished: Ticket opened", … (no place). */
export function statusText(state: ChatState, sourceLabel: (source: string) => string): string {
  switch (state.kind) {
    case "none":
      return "Not in a workflow yet"
    case "running":
      return "Working…"
    case "customer":
      return "Waiting for the customer"
    case "event":
      return state.source
        ? `Waiting for a system update (${sourceLabel(state.source)})`
        : "Waiting for a system update"
    case "timer":
      return "Waiting for time to pass"
    case "human":
      return "With a person from the team"
    case "finished":
      return `Finished: ${outcomeLabel(state.outcome)}`
    case "cancelled":
      return "Stopped: the conversation was cancelled"
    case "failed":
      return "Stopped: something went wrong"
    default:
      return unreachable(state)
  }
}

/** A failure reason as the author reads it: the first sentence, capitalised. */
export function plainReason(reason: string): string {
  const trimmed = reason.trim()

  if (!trimmed) return ""

  const text = trimmed.charAt(0).toUpperCase() + trimmed.slice(1)

  return /[.!?]$/.test(text) ? text : `${text}.`
}

/** An event source's name as the author reads it (`title`, else the name in words). */
export function sourceLabelOf(sources: readonly { name: string; title?: string | null }[]) {
  // An event source's plain `title` ("Ticket updates from the support desk"), else its name in words.
  return (source: string) =>
    sources.find((s) => s.name === source)?.title?.trim() || humanize(source)
}
