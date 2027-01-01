/**
 * "Replay this chat on the new version": after an edit, a new test
 * chat on the latest saved draft re-sends what the author did — the same customer turns (says
 * and taps), system updates and clock jumps, in order — and stops at the first difference: a
 * tapped button the new version no longer offers. A tap is matched by its button id, else by
 * its label, against the newest reply that offers buttons (each question's payloads are new).
 */
import { matchChoice, type RecordedAction } from "@/entities/scenario"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { PreviewFeed, PreviewMessage } from "@/shared/api/builder/dto"
import type { ApiError } from "@/shared/api/builder/errors"
import { defined } from "@/shared/lib/defined"

import { laterCursor, mergeMessages, newMessageId } from "./feed"

/** The builder calls a replay makes. */
export type ReplayApi = Pick<
  BuilderApi,
  "sendPreviewTurn" | "postPreviewEvent" | "advancePreviewClock" | "previewMessages"
>

/** How a replay went: the new feed, how far it got and why it stopped. */
export interface ReplayResult {
  /** The conversation after the replay (everything the new chat holds). */
  feed: PreviewFeed
  /** How many recorded actions were re-sent. */
  done: number
  /** Why the replay stopped early (null: every action was re-sent). */
  stopped: string | null
  error: ApiError | null
}

interface MergedInput {
  feed: PreviewFeed
  more: PreviewFeed
}

function merged({ feed, more }: MergedInput): PreviewFeed {
  return {
    conversation_id: feed.conversation_id,
    cursor: laterCursor(feed.cursor, more.cursor),
    messages: mergeMessages({ messages: feed.messages, more: more.messages }),
  }
}

/** The newest reply that offers buttons. */
function lastChoices(feed: PreviewFeed): PreviewMessage | null {
  for (let i = feed.messages.length - 1; i >= 0; i--) {
    const m = defined(feed.messages[i], "feed.messages[i]")

    if (m.direction === "out" && (m.choices?.length ?? 0) > 0) return m
  }

  return null
}

interface ReplayActionsInput {
  api: ReplayApi
  previewId: string
  initial: PreviewFeed
  actions: readonly RecordedAction[]
}

/** Re-sends a recording's actions to a preview, stopping at the first difference. */
export async function replayActions({
  api,
  previewId,
  initial,
  actions,
}: ReplayActionsInput): Promise<ReplayResult> {
  let feed = initial
  let done = 0

  for (const action of actions) {
    let answer

    if (action.kind === "says") {
      answer = await api.sendPreviewTurn(previewId, {
        message_id: newMessageId(),
        text: action.text,
        after: feed.cursor,
      })
    } else if (action.kind === "taps") {
      const choice = matchChoice(lastChoices(feed)?.choices ?? [], action)

      if (!choice)
        return {
          feed,
          done,
          stopped: `The chat went differently: the customer tapped ‘${action.label}’ before, and the new version does not offer it here.`,
          error: null,
        }

      answer = await api.sendPreviewTurn(previewId, {
        message_id: newMessageId(),
        button: choice.payload,
        after: feed.cursor,
      })
    } else if (action.kind === "event") {
      answer = await api.postPreviewEvent(previewId, {
        source: action.source,
        status: action.status,
        after: feed.cursor,
      })
    } else {
      const moved = await api.advancePreviewClock({
        previewId,
        advance: action.advance,
        after: feed.cursor,
      })

      answer = moved.ok ? { ...moved, data: moved.data.feed } : moved
    }

    if (!answer.ok) return { feed, done, stopped: "The replay was refused.", error: answer.error }

    feed = merged({ feed, more: answer.data })
    done += 1
  }

  const all = await api.previewMessages({ previewId, after: null })

  return {
    feed: all.ok ? merged({ feed, more: all.data }) : feed,
    done,
    stopped: null,
    error: null,
  }
}
