import { describe, expect, it } from "vitest"

import { categoryLabel, checkLabel, isNoReply } from "@/features/check-run/model/diagnosis/words"

describe("diagnosis check words", () => {
  it("describes changing-data routes as a requirement, not an observed data change", () => {
    expect(categoryLabel("DATA_CHANGES_MID_RUN")).toBe(
      "The route needs different data on a later read",
    )
  })
  it.each([
    ["says", "Reply contains"],
    ["never_says", "Reply never contains"],
    ["cursor", "Current card"],
    ["status", "Run status"],
    ["last_edge", "Last route taken"],
    ["ctx", "Saved value"],
    ["tool_calls", "Tool calls"],
    ["outcome", "Outcome"],
    ["outcomes", "Outcome"],
    ["visited", "Visited cards"],
    ["visit_count", "Visit count"],
    ["created", "Created records"],
    ["reply", "Reply"],
  ])("labels %s case-insensitively", (kind, label) => {
    expect(checkLabel(kind)).toBe(label)
    expect(checkLabel(kind.toUpperCase())).toBe(label)
  })

  it("preserves the saved value path with either case of prefix", () => {
    expect(checkLabel("ctx.customer.balance")).toBe("Saved value customer.balance")
    expect(checkLabel("CTX.Customer.firstName")).toBe("Saved value Customer.firstName")
  })

  it("humanizes unknown kinds without all capitals or inherited properties", () => {
    expect(checkLabel("FUTURE_CHECK")).toBe("Future check")
    expect(checkLabel("constructor")).toBe("Constructor")
    expect(checkLabel("")).toBe("")
  })

  it.each([
    { actual: [] },
    { actual: null },
    { actual: "" },
    { actual: "   " },
    { actual: "[]" },
    { actual: "replies []" },
    { actual: " replies [ ] " },
    { actual: "replies none" },
    { actual: "REPLIES NONE" },
    { actual: "no reply" },
    { actual: "No reply." },
    { actual: "no replies" },
  ])("recognizes a missing reply: $actual", ({ actual }) => {
    for (const kind of ["says", "SAYS", "reply", "REPLY", "never_says"])
      expect(isNoReply(kind, actual)).toBe(true)
  })

  it.each([
    { actual: ["Hi"] },
    { actual: "Hi" },
    { actual: "replies ['Hi']" },
    { actual: "There was no reply to the restart request" },
    { actual: { text: "Hi" } },
    { actual: false },
    { actual: 0 },
  ])("does not discard a populated or non-reply value: $actual", ({ actual }) => {
    expect(isNoReply("says", actual)).toBe(false)
  })

  it("does not call empty values on other checks a missing reply", () => {
    for (const kind of ["cursor", "status", "visited", "ctx.reply", "UNKNOWN"]) {
      expect(isNoReply(kind, null)).toBe(false)
      expect(isNoReply(kind, [])).toBe(false)
      expect(isNoReply(kind, "")).toBe(false)
    }
  })
})
