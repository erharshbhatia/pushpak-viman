/** Save as test says what the test will replay and check, and names it by where the chat ended. */
import { describe, expect, it } from "vitest"

import { suggestedName, whatItChecks } from "@/pages/chat/model/save-as-test"

import { traversalReport, visit } from "./support/dto-factories"

const report = (status: string, cursor: string, outcome: string | null) =>
  traversalReport({ status, cursor, outcome })

describe("Save as test", () => {
  it("names a test by its ending, else by where the chat stopped", () => {
    expect(suggestedName(report("COMPLETED", "done", "TICKET_OPENED"))).toBe("Ticket opened")
    expect(suggestedName(report("AWAITING_INPUT", "pick_method", null))).toBe(
      "Stops at Pick method",
    )
    expect(suggestedName(null)).toBe("New test")
    const titled = traversalReport({ status: "AWAITING_INPUT", cursor: "ask", outcome: null }, [
      visit({ node_id: "ask", node_title: "Ask: Pay now?" }),
    ])

    expect(suggestedName(titled)).toBe("Stops at Ask: Pay now?")
    expect(suggestedName(titled, new Map([["ask", "Ask: Pay quoted amount now?"]]))).toBe(
      "Stops at Ask: Pay quoted amount now?",
    )
  })

  it("says what it replays and checks", () => {
    const plan = whatItChecks({
      actions: [
        { kind: "taps", button: "yes", label: "Yes" },
        { kind: "event", source: "instance_operation", status: "SUCCEEDED" },
        { kind: "clock", advance: "1h" },
      ],
      ending: {
        status: "AWAITING_INPUT",
        cursor: "find_account/confirm_account",
        outcome: null,
        writes: { "instances.restart": 2 },
      },
    })

    expect(plan.replays).toBe("2 customer messages, 1 system update, 1 time jump")
    expect(plan.checks).toEqual([
      "the bot is waiting for the customer to answer at ‘Confirm account’",
      "‘instances.restart’ runs 2 times",
    ])
    expect(
      whatItChecks({
        actions: [],
        ending: { status: "COMPLETED", cursor: null, outcome: "RESTARTED", writes: {} },
      }).checks,
    ).toEqual(["it ends ‘Restarted’"])
  })
})
