import { describe, expect, it } from "vitest"

import { changesOf } from "@/entities/flow"
import { childAt } from "@/shared/lib/guards"
import { firstDifference } from "@/shared/lib/json"

describe("childAt", () => {
  it("reads an array by index and an object by its own key only", () => {
    expect(childAt(["a", "b"], "1")).toBe("b")
    expect(childAt(["a"], "length")).toBeUndefined()
    expect(childAt({ a: 1 }, "a")).toBe(1)
    expect(childAt({ a: 1 }, "toString")).toBeUndefined()
    expect(childAt("text", "0")).toBeUndefined()
    expect(childAt(null, "a")).toBeUndefined()
  })

  it("lets a run's change read its value before through arrays", () => {
    const [change] = changesOf({
      seq: 1,
      depth: 0,
      graph: "g@1",
      node_id: "n",
      node_type: "SET",
      status: "COMPLETED",
      edge_label: null,
      to_node_id: null,
      started_at: "2026-01-01T00:00:00Z",
      ended_at: "2026-01-01T00:00:01Z",
      messages_sent: 0,
      input: { accounts: [{ account_id: "1" }] },
      writes: { "ctx.accounts.0.account_id": "2" },
    })

    expect(change).toMatchObject({ name: "accounts.0.account_id", before: "1", after: "2" })
  })

  it("lets firstDifference name the array index that differs", () => {
    expect(firstDifference({ a: { list: [1, 2] }, b: { list: [1, 3] } })).toBe(".list.1: 2 != 3")
  })
})
