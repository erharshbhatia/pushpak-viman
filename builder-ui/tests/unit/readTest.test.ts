/** A published version's Tests page: a saved test read out in plain words, read-only. */
import { describe, expect, it } from "vitest"

import { readTest } from "@/pages/view/model/read-test"

describe("readTest", () => {
  it("reads every script entry in plain words, numbered", () => {
    const read = readTest({
      id: "ticket",
      title: "Ticket opened",
      script: [
        { user: "my GPU is slow" },
        { user: { button: "choice.yes" } },
        { user: { attachment: "screenshot.png" } },
        { expect: { status: "AWAITING_INPUT", says: ["account", "number"], never_says: "sorry" } },
        { advance: "1h" },
        { event: { source: "gpucloud.ticket", status: "RESOLVED" } },
        { fault: { tool: "gpucloud.lookup" } },
        { contact: { new: true } },
        { crash: {} },
        { unknown: 1 },
      ],
    })

    expect(read.title).toBe("Ticket opened")
    expect(read.lines.map((l) => [l.n, l.label, l.words])).toEqual([
      [1, "Customer", "says ‘my GPU is slow’"],
      [2, "Customer", "taps Yes"],
      [3, "Customer", "sends a file"],
      [
        4,
        "Bot should be",
        "waiting for the customer to answer · says ‘account’, ‘number’ · never says ‘sorry’",
      ],
      [5, "Time passes", "1h"],
      [6, "System update", "Ticket says Resolved"],
      [7, "A system fails", "Lookup"],
      [8, "Switch chat", "the customer writes from another chat"],
      [9, "Restart", "the worker restarts"],
      [10, "Other", "an entry this page cannot read (see JSON)"],
    ])
  })

  it("names checks it cannot word and points to the JSON", () => {
    const read = readTest({
      script: [{ expect: { status: "COMPLETED", binding: { act: "ANSWER" } } }],
      assert: { outcome: "TICKET_OPENED", visited: ["a", "b"], decisions: {} },
    })

    expect(read.lines[0]?.words).toBe("finished · 1 more check (see JSON)")
    expect(read.checks).toEqual([
      "It should end with ‘Ticket opened’.",
      "It should pass 2 cards in order.",
      "1 more check (see JSON).",
    ])
    expect(JSON.parse(read.json)).toMatchObject({ assert: { outcome: "TICKET_OPENED" } })
  })

  it("reads a test with no script or checks", () => {
    expect(readTest({ title: "Empty" })).toMatchObject({ lines: [], checks: [] })
  })
})
