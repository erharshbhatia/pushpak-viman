/**
 * A workflow's history in words (`GET /graphs/{id}/events`, newest first):
 * one plain line per thing that happened, runs of draft saves folded into one line, and the
 * engineering facts of an event. Pure.
 */

import { personName } from "@/entities/flow"
import type { GraphEvent } from "@/shared/api/builder/dto"
import { isString } from "@/shared/lib/guards"

type EventFacts = Pick<GraphEvent, "kind" | "version" | "details">

/** A finished check, in words after a person ("tests passed") and on their own ("Tests passed"). */
const CHECK_WORDS = {
  PASSED: "tests passed",
  FAILED: "tests did not pass",
  OTHER: "tests finished",
} as const satisfies Record<string, string>

function checkWords(event: EventFacts): string {
  const status = event.details.status

  if (status === "PASSED" || status === "FAILED") return CHECK_WORDS[status]

  return CHECK_WORDS.OTHER
}

function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** What happened, as a sentence part after the person ("made version 2 live"). */
export function eventWords(event: EventFacts): string {
  const v = event.version !== null ? `version ${event.version}` : "a version"

  switch (event.kind) {
    case "DRAFT_CREATED":
      return "started a draft"
    case "DRAFT_SAVED":
      return "saved the draft"
    case "DRAFT_DELETED":
      return "discarded the draft"
    case "CHECK_REQUESTED":
      return "ran the tests"
    case "CHECK_FINISHED":
      return checkWords(event)
    case "PUBLISHED":
      return `saved ${v}`
    case "ACTIVATED":
      return `made ${v} live`
    case "RETIRED":
      return `retired ${v}`
    case "IMPORTED":
      return `imported ${v}`
    case "DEACTIVATED":
      return "took it offline"
    default:
      return String(event.kind).toLowerCase().replace(/_/g, " ")
  }
}

/** The same happenings without a person: no "Someone …". */
export function passiveWords(event: EventFacts): string {
  const v = event.version !== null ? `Version ${event.version}` : "A version"

  switch (event.kind) {
    case "DRAFT_CREATED":
      return "Changes were started"
    case "DRAFT_SAVED":
      return "Changes were saved"
    case "DRAFT_DELETED":
      return "The changes were discarded"
    case "CHECK_REQUESTED":
      return "The tests were run"
    case "CHECK_FINISHED":
      return capitalise(checkWords(event))
    case "PUBLISHED":
      return `${v} was saved`
    case "ACTIVATED":
      return `${v} was made live`
    case "RETIRED":
      return `${v} was retired`
    case "IMPORTED":
      return `${v} was imported`
    case "DEACTIVATED":
      return "It was taken offline"
    default:
      return capitalise(eventWords(event))
  }
}

/** One line of the history: an event, or a run of draft saves folded together. */
export interface HistoryLine {
  first: GraphEvent
  count: number
}

/** Consecutive draft saves become one line (newest first, as the trail comes). */
export function foldSaves(events: readonly GraphEvent[]): HistoryLine[] {
  const out: HistoryLine[] = []

  for (const event of events) {
    const last = out.at(-1)

    if (last && event.kind === "DRAFT_SAVED" && last.first.kind === "DRAFT_SAVED") last.count += 1
    else out.push({ first: event, count: 1 })
  }

  return out
}

/** One history line: "Asha made version 1 live", else "Version 1 was made live". */
export function historyText(
  event: Pick<GraphEvent, "kind" | "version" | "details" | "actor">,
  count = 1,
): string {
  const person = personName(event.actor)

  if (count > 1)
    return person
      ? `${person} edited the changes (${count} saves)`
      : `Changes were saved (${count} saves)`

  return person ? `${person} ${eventWords(event)}` : passiveWords(event)
}

/** An event's details for engineers: "key: value · key: value", empty values left out. */
export function eventDetails(event: Pick<GraphEvent, "details">): string {
  return Object.entries(event.details)
    .flatMap(([k, v]) => {
      if (v === null || v === undefined) return []

      return [`${k}: ${isString(v) ? v : JSON.stringify(v)}`]
    })
    .join(" · ")
}
