/**
 * The words and the ending "Save as test" builds from a test chat: what
 * the customer opened with, where the chat ended, a name to start from, and what the test will
 * replay and check. Pure.
 */
import { nodeName, outcomeLabel } from "@/entities/flow"
import type { RecordedAction } from "@/entities/scenario"
import { STATUS_WORDS } from "@/entities/scenario"
import { framePath, writeCounts, type ChatEnding } from "@/features/test-from-chat"
import type { PreviewTraversal } from "@/shared/api/builder/dto"
/**
 * The words and the ending "Save as test" builds from a test chat: what
 * the customer opened with, where the chat ended, a name to start from, and what the test will
 * replay and check. Pure.
 */
import { lookup } from "@/shared/lib/guards"

import type { ChatMessage } from "../api/chat"

/** What the preview sent as the customer to start (its start intent's words). */
export function openingTexts(messages: readonly ChatMessage[]): string[] {
  return messages.flatMap((m) => {
    if (m.direction !== "in" || !(m.message_id ?? "").startsWith("preview:")) return []

    const text = m.text ?? ""

    return text ? [text] : []
  })
}

/** Where the chat is now, as the ending a saved test checks (nothing when it never ran). */
export function endingOf(report: PreviewTraversal | null): ChatEnding {
  if (!report) return { status: null, cursor: null, outcome: null, writes: {} }

  const { traversal } = report

  return {
    status: traversal.status,
    cursor: traversal.status === "COMPLETED" ? null : framePath(traversal.frames, traversal.cursor),
    outcome: traversal.outcome,
    writes: writeCounts(report.tool_calls),
  }
}

/** A name to start from: the ending in words ("Ticket opened"), else where the chat stopped. */
export function suggestedName(
  report: PreviewTraversal | null,
  names?: ReadonlyMap<string, string>,
): string {
  if (!report) return "New test"

  const t = report.traversal

  if (t.status === "COMPLETED" && t.outcome) return outcomeLabel(t.outcome)

  return t.cursor ? `Stops at ${stepTitle({ report, nodeId: t.cursor, names })}` : "New test"
}

interface StepTitleInput {
  report: PreviewTraversal | null
  nodeId: string
  names?: ReadonlyMap<string, string>
}

/** A step as the chat names it: its name on the page, its display title from the run, else its id in words. */
export function stepTitle({ report, nodeId, names }: StepTitleInput): string {
  const title = (report?.visits ?? []).toReversed().find((v) => v.node_id === nodeId)?.node_title

  return names?.get(nodeId) ?? (title?.trim() || nodeName(nodeId))
}

interface PluralInput {
  n: number
  one: string
  many: string
}

function plural({ n, one, many }: PluralInput): string {
  return `${n} ${n === 1 ? one : many}`
}

interface WhatItChecksInput {
  actions: readonly RecordedAction[]
  ending: ChatEnding
  nameOf?: (nodeId: string) => string
  standalone?: boolean
}

/** What a test saved from this chat replays and checks, in words, before it is saved. */
export function whatItChecks({
  actions,
  ending,
  nameOf = nodeName,
  standalone = false,
}: WhatItChecksInput): { replays: string; checks: string[] } {
  const counts: Record<RecordedAction["kind"], number> = { says: 0, taps: 0, event: 0, clock: 0 }

  for (const action of actions) counts[action.kind] += 1

  const said = counts.says + counts.taps
  const parts = [
    plural({ n: said + (standalone ? 0 : 1), one: "customer message", many: "customer messages" }),
  ]

  if (counts.event)
    parts.push(plural({ n: counts.event, one: "system update", many: "system updates" }))

  if (counts.clock) parts.push(plural({ n: counts.clock, one: "time jump", many: "time jumps" }))

  const checks: string[] = []

  if (ending.status === "COMPLETED" && ending.outcome)
    checks.push(`it ends ‘${outcomeLabel(ending.outcome)}’`)
  else if (ending.status) {
    const at = ending.cursor
      ? ` at ‘${nameOf(ending.cursor.split("/").pop() ?? ending.cursor)}’`
      : ""

    checks.push(
      `the bot is ${lookup(STATUS_WORDS, ending.status) ?? ending.status.toLowerCase()}${at}`,
    )
  }

  for (const [tool, n] of Object.entries(ending.writes))
    checks.push(`‘${tool}’ runs ${plural({ n, one: "time", many: "times" })}`)

  return { replays: parts.join(", "), checks }
}
