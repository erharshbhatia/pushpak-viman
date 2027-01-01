/**
 * The mock world's controls as calls, apart from their form so they are
 * testable without a DOM: a mock event, and a clock advance checked before it is sent. Both
 * answer with the conversation's feed after `after`, which the chat merges in.
 */

import { labelOf, specNodes } from "@/entities/flow"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { PreviewEvent, PreviewFeed, PreviewOptions } from "@/shared/api/builder/dto"
import type { ApiError } from "@/shared/api/builder/errors"
import type { ApiResult } from "@/shared/api/builder/http"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { parseDuration } from "./clock-duration"

/** The builder calls the mock world's controls make. */
export type ControlsApi = Pick<BuilderApi, "postPreviewEvent" | "advancePreviewClock">

/** A system update to send into the mock world. */
export interface MockEvent {
  source: string
  status: string
  /**
   * The record the update is about. Omitted: the API defaults to the record this chat
   * created and is waiting on, so the author never types one.
   */
  key?: string | null
}

/** The event sources a workflow waits on or links an action to (`WAIT_EVENT` source, `ACT` correlate). */
export function sourcesUsed(spec: JsonObject | null | undefined): Set<string> {
  const out = new Set<string>()

  for (const node of spec ? specNodes(spec) : []) {
    if (node.type === "WAIT_EVENT" && node.source !== null) out.add(node.source)

    const correlated = asObject(node.stored.correlate).source

    if (typeof correlated === "string") out.add(correlated)
  }

  return out
}

/**
 * The update sources "Send a system update" offers: the ones the workflow
 * uses; all of them when it uses none the test world knows (a subgraph may wait elsewhere).
 */
export function sourcesFor(
  options: PreviewOptions,
  spec: JsonObject | null | undefined,
): PreviewOptions["event_sources"] {
  const used = sourcesUsed(spec)
  const mine = options.event_sources.filter((s) => used.has(s.name))

  return mine.length > 0 ? mine : options.event_sources
}

/** The statuses the mock can send for `source` (empty for an unknown source). */
export function statusesFor(options: PreviewOptions, source: string): string[] {
  return eventChoices(options, source).map((c) => c.value)
}

/**
 * The statuses of `source` with plain labels: the preview options list the values
 * (`statuses[]`) and their `status_labels{value: label}`; a value without a label reads as
 * words.
 */
export function eventChoices(
  options: PreviewOptions,
  source: string,
): { value: string; label: string }[] {
  const found = options.event_sources.find((s) => s.name === source)

  if (!found) return []

  return found.statuses.flatMap((value) =>
    value === "" ? [] : [{ value, label: found.status_labels?.[value]?.trim() || labelOf(value) }],
  )
}

interface SendMockEventInput {
  api: ControlsApi
  previewId: string
  event: MockEvent
  after: string | null
}

/** Sends a system update; answers with the feed after `after`. */
export function sendMockEvent({
  api,
  previewId,
  event,
  after,
}: SendMockEventInput): Promise<ApiResult<PreviewFeed>> {
  const body: PreviewEvent = { source: event.source, status: event.status }
  const key = event.key?.trim()

  if (key) body.key = key

  body.after = after

  return api.postPreviewEvent(previewId, body)
}

/** How a clock jump went: the new time and feed, or why it was not sent. */
export type ClockMove =
  | { ok: true; text: string; clockAt: string; feed: PreviewFeed }
  | { ok: false; error: ApiError | string }

interface AdvanceClockInput {
  api: ControlsApi
  previewId: string
  raw: string
  after: string | null
}

/** Move the world's clock by `raw` (`15m`, `1h30m`; at most 30 days); a bad duration is never sent. */
export async function advanceClock({
  api,
  previewId,
  raw,
  after,
}: AdvanceClockInput): Promise<ClockMove> {
  const parsed = parseDuration(raw)

  if (!parsed.ok) return { ok: false, error: parsed.reason }

  const result = await api.advancePreviewClock({ previewId, advance: parsed.text, after })

  if (!result.ok) return { ok: false, error: result.error }

  return { ok: true, text: parsed.text, clockAt: result.data.clock_at, feed: result.data.feed }
}
