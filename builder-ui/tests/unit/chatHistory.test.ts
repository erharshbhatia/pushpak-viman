/** Stored chats, the pure parts: filters in the address, paging, words, the download. */
import { describe, expect, it } from "vitest"

import type { ChatMessage } from "@/pages/chat/api/chat"
import { liveCustomers } from "@/pages/chat/model/history/customers"
import {
  fitsAddress,
  isFiltered,
  NO_FILTERS,
  readFilters,
  toQuery,
  writeFilters,
  type ConversationFilters,
} from "@/pages/chat/model/history/filters"
import {
  cursorOf,
  nextPage,
  previousPage,
  rangeWords,
  viewFor,
} from "@/pages/chat/model/history/paging"
import { sharedMessages } from "@/pages/chat/model/history/shared"
import { transcriptFile } from "@/pages/chat/model/history/transcript-file"
import { dayStarts, lastMessageWords, runWords } from "@/pages/chat/model/history/words"

import { conversationRow, run } from "./support/chat-history"
import { previewOptions } from "./support/dto-factories"

const FULL: ConversationFilters = {
  search: "restart",
  status: "with_person",
  language: "hi",
  graphId: "restart_instance",
  when: "dates",
  from: "2026-12-01",
  to: "2026-12-31",
}

describe("conversation filters", () => {
  it("round-trip through the address, and the plain page has none", () => {
    expect(readFilters(writeFilters(FULL))).toEqual(FULL)
    expect(writeFilters(NO_FILTERS).toString()).toBe("")
    expect(readFilters(new URLSearchParams())).toEqual(NO_FILTERS)
    expect(readFilters(new URLSearchParams("when=7d")).when).toBe("7d")
    expect(readFilters(new URLSearchParams("when=dates")).when).toBe("dates")
    expect([isFiltered(NO_FILTERS), isFiltered(FULL)]).toEqual([false, true])
  })

  it("ignore what the address cannot mean", () => {
    expect(readFilters(new URLSearchParams("status=lost&when=ever&from=2026-02-31"))).toEqual(
      NO_FILTERS,
    )
  })

  it("keep a phone number out of the address, however it is written", () => {
    for (const number of ["5550100001", "+1 (555) 010-0001", "call 555 010 0001 back"]) {
      expect(fitsAddress(number)).toBe(false)
      expect(writeFilters({ ...NO_FILTERS, search: number }).toString()).toBe("")
    }

    for (const words of ["0001", "gpu-nil-01", "restart 2 of 8"])
      expect(fitsAddress(words)).toBe(true)
  })

  it("ask the engine for whole local days, with the last day included", () => {
    const today = new Date(2026, 11, 31, 15, 30)
    const dates = toQuery({ filters: FULL, cursor: "c2", today })

    expect(dates).toMatchObject({
      q: "restart",
      status: "with_person",
      language: "hi",
      graph_id: "restart_instance",
      since: new Date(2026, 11, 1).toISOString(),
      until: new Date(2027, 0, 1).toISOString(),
      cursor: "c2",
      limit: 25,
    })
    const week = toQuery({ filters: { ...NO_FILTERS, when: "7d" }, cursor: null, today })

    expect(week.since).toBe(new Date(2026, 11, 25).toISOString())
    expect(week.until).toBeUndefined()
    expect(toQuery({ filters: NO_FILTERS, cursor: null, today }).since).toBeUndefined()
  })
})

describe("paging", () => {
  it("walks forward and back by cursor, and other filters start at page 1", () => {
    const first = viewFor({ key: "", starts: [] }, "a")
    const third = nextPage(nextPage(first, "c2"), "c3")

    expect(cursorOf(first)).toBeNull()
    expect(cursorOf(third)).toBe("c3")
    expect(cursorOf(previousPage(third))).toBe("c2")
    expect(viewFor(third, "a")).toBe(third)
    expect(viewFor(third, "b").starts).toEqual([])
    expect(rangeWords({ view: third, shown: 10, total: 60 })).toBe("51–60 of 60")
    expect(rangeWords({ view: first, shown: 25, total: 60 })).toBe("1–25 of 60")
    expect(rangeWords({ view: first, shown: 1, total: 1 })).toBe("1 chat")
  })
})

const at = (id: string, day: number) => ({ id, at: new Date(2026, 11, day, 10).toISOString() })

describe("words", () => {
  it("read a menu start and a run's end in words", () => {
    expect(
      lastMessageWords(conversationRow({ last_customer_text: "re1c:intent:RESTART_INSTANCE" })),
    ).toMatch(/^Starts ‘.*’ from the menu$/)
    expect(runWords(run({ status: "COMPLETED", outcome: "restarted" }))).toBe("finished: Restarted")
    expect(runWords(run({ status: "AWAITING_INPUT" }))).toBe("waiting for the customer to answer")
  })

  it("mark days only when a chat spans more than one", () => {
    expect([...dayStarts([at("a", 30), at("b", 30)])]).toEqual([])
    expect([...dayStarts([at("a", 30), at("b", 30), at("c", 31)])]).toEqual(["a", "c"])
  })
})

describe("the download", () => {
  const messages: ChatMessage[] = [
    {
      id: "1",
      direction: "out",
      at: "2026-12-31T10:00:00Z",
      text: "Which one?",
      choices: [
        { label: "gpu-1", payload: "p1" },
        { label: "gpu-2", payload: "p2" },
      ],
    },
    { id: "2", direction: "in", at: "2026-12-31T10:00:05Z", text: "gpu-2" },
  ]

  it("says who said what, names no customer in the file name, and says when it is cut", () => {
    const file = transcriptFile({
      conversationId: "01900000-0000-7000-8000-0000000000c1",
      facts: [["Contact", "••••0001"]],
      messages,
      truncated: true,
      now: new Date(2026, 11, 31, 12),
    })

    expect(file.filename).toBe("chat-2026-12-31-000000c1.txt")
    expect(file.text).toContain("Contact: ••••0001")
    expect(file.text).toMatch(/\] Assistant: Which one\?\n {4}Choices: gpu-1 \| gpu-2\n/)
    expect(file.text).toContain("] Customer: gpu-2")
    expect(file.text).toContain("Only the latest 2 messages")
  })
})

describe("a shared chat", () => {
  it("is words and choices, with nothing about how a reply was decided", () => {
    const [message] = sharedMessages({
      name: "n",
      saved_at: "2026-12-31T10:00:00Z",
      truncated: false,
      messages: [
        { direction: "out", at: "2026-12-31T10:00:00Z", text: "Pick", choices: ["A", "A"] },
      ],
    })

    expect(message?.meta).toBeUndefined()
    expect(message?.choices?.map((choice) => choice.payload)).toEqual(["choice-0", "choice-1"])
  })
})

const fixture = (id: string) => ({
  id,
  title: id,
  summary: `About ${id}`,
  covers: { intents: ["X"], tools: [] },
})

describe("who a live chat runs as", () => {
  it("is each demo customer once, and none without a key", () => {
    const options = previewOptions({
      fixtures: [fixture("healthy"), fixture("hot")],
      customers: [
        { fixture: "healthy", user_key: "5550100001", label: "Nilgiri Vision Labs" },
        { fixture: "hot", user_key: "5550100001", label: "Nilgiri again" },
        { fixture: "hot", user_key: "", label: "Nobody" },
      ],
    })

    expect(liveCustomers(options).map((c) => c.name)).toEqual(["Nilgiri Vision Labs"])
    expect(liveCustomers(undefined)).toEqual([])
  })
})
