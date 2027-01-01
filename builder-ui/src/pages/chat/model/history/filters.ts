/**
 * The conversations list's search and filters, kept in the address (`?q=restart&status=open`) so
 * Back works and a view can be bookmarked. Anything unreadable in the address is ignored.
 *
 * A search that looks like a phone number never goes into the address (`fitsAddress`): the page
 * holds it only while it is open.
 */
import { isOneOf } from "@/shared/lib/guards"

import type { ChatStatus, ConversationQuery } from "../../api/chat"

export const PAGE_SIZE = 25

/** The engine's limit on `q`. */
export const MAX_SEARCH = 200

export const STATUSES = ["open", "with_person", "closed"] as const satisfies readonly ChatStatus[]

/** The quick ranges, and `dates` for two days picked by hand. */
export const WHENS = ["any", "today", "7d", "30d", "dates"] as const
export type When = (typeof WHENS)[number]

export const WHEN_LABELS = {
  any: "Any time",
  today: "Today",
  "7d": "Last 7 days",
  "30d": "Last 30 days",
  dates: "Choose dates…",
} satisfies Record<When, string>

export interface ConversationFilters {
  search: string
  status: ChatStatus | null
  language: string | null
  graphId: string | null
  when: When
  /** Local calendar days (`2026-12-31`), used when `when` is `dates`; both inclusive. */
  from: string | null
  to: string | null
}

export const NO_FILTERS: ConversationFilters = {
  search: "",
  status: null,
  language: null,
  graphId: null,
  when: "any",
  from: null,
  to: null,
}

/** The days each quick range looks back, today included. */
const DAYS_BACK = { today: 0, "7d": 6, "30d": 29 } satisfies Record<
  Exclude<When, "any" | "dates">,
  number
>

const DAY = /^(\d{4})-(\d{2})-(\d{2})$/

/** A `YYYY-MM-DD` day as the local midnight it starts at, or null when it is not a real day. */
function midnight(day: string | null): Date | null {
  const parts = DAY.exec(day ?? "")

  if (!parts) return null

  const [year, month, date] = [Number(parts[1]), Number(parts[2]), Number(parts[3])]
  const at = new Date(year, month - 1, date)

  return at.getMonth() === month - 1 && at.getDate() === date ? at : null
}

function readDay(raw: string | null): string | null {
  return midnight(raw) ? raw : null
}

/** A short value from the address, or null. */
function readText(raw: string | null, max: number): string | null {
  const value = raw?.trim() ?? ""

  return value && value.length <= max ? value : null
}

export function readFilters(params: URLSearchParams): ConversationFilters {
  const status = params.get("status")
  const when = params.get("when")
  const from = readDay(params.get("from"))
  const to = readDay(params.get("to"))
  const quick = isOneOf(WHENS, when) ? when : "any"

  return {
    search: (params.get("q") ?? "").trim().slice(0, MAX_SEARCH),
    status: isOneOf(STATUSES, status) ? status : null,
    language: readText(params.get("language"), 20),
    graphId: readText(params.get("workflow"), 100),
    when: from !== null || to !== null ? "dates" : quick,
    from,
    to,
  }
}

/** The address of these filters; what is not set is left out, and a phone number never goes in. */
export function writeFilters(filters: ConversationFilters): URLSearchParams {
  const params = new URLSearchParams()

  if (filters.search && fitsAddress(filters.search)) params.set("q", filters.search)

  if (filters.status) params.set("status", filters.status)

  if (filters.language) params.set("language", filters.language)

  if (filters.graphId) params.set("workflow", filters.graphId)

  if (filters.when !== "any") params.set("when", filters.when)

  if (filters.when === "dates" && filters.from) params.set("from", filters.from)

  if (filters.when === "dates" && filters.to) params.set("to", filters.to)

  return params
}

/** Seven or more digits, however they are spaced: long enough to be someone's number. */
const LONG_NUMBER = /\d(?:[\s().+-]*\d){6,}/

/** Whether a search may stand in the address: not when it holds what could be a phone number. */
export function fitsAddress(search: string): boolean {
  return !LONG_NUMBER.test(search)
}

/** Whether anything narrows the list. */
export function isFiltered(filters: ConversationFilters): boolean {
  return (
    filters.search !== "" ||
    filters.status !== null ||
    filters.language !== null ||
    filters.graphId !== null ||
    filters.when !== "any"
  )
}

/** The instants a date range covers: from the first day's local midnight to the end of the last. */
function instants(filters: ConversationFilters, today: Date): { since?: string; until?: string } {
  if (filters.when === "any") return {}

  if (filters.when === "dates") {
    const from = midnight(filters.from)
    const to = midnight(filters.to)

    return {
      since: from?.toISOString(),
      until: to ? dayAfter(to, 1).toISOString() : undefined,
    }
  }

  return { since: dayAfter(today, -DAYS_BACK[filters.when]).toISOString() }
}

/** Local midnight `days` after the day of `date` (right across a clock change). */
function dayAfter(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days)
}

interface QueryInput {
  filters: ConversationFilters
  cursor: string | null
  /** Any moment of today. */
  today: Date
}

/** What the engine is asked for. */
export function toQuery({ filters, cursor, today }: QueryInput): ConversationQuery {
  return {
    q: filters.search || undefined,
    status: filters.status ?? undefined,
    language: filters.language ?? undefined,
    graph_id: filters.graphId ?? undefined,
    ...instants(filters, today),
    cursor: cursor ?? undefined,
    limit: PAGE_SIZE,
  }
}
