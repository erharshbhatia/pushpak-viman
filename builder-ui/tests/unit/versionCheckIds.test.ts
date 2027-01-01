/** A stored version's runs, found again from the audit trail for its Tests page. */
import { describe, expect, it } from "vitest"

import { versionCheckIds } from "@/features/check-run/model/report"
import type { JsonObject } from "@/shared/lib/json"

import { graphEvent } from "./support/dto-factories"

const requested = (at: string, details: JsonObject) =>
  graphEvent("CHECK_REQUESTED", { at, details })

describe("versionCheckIds", () => {
  it("lists this version's runs newest first, skipping drafts, other versions and explore runs", () => {
    const events = [
      requested("2026-12-10T10:00:00Z", { kind: "GATE", check_id: "old", graph_version: 1 }),
      requested("2026-12-10T12:00:00Z", { kind: "GATE", check_id: "new", graph_version: 1 }),
      requested("2026-12-10T13:00:00Z", { kind: "GATE", check_id: "v2", graph_version: 2 }),
      requested("2026-12-10T14:00:00Z", { kind: "GATE", check_id: "draft", draft_revision: 1 }),
      requested("2026-12-10T15:00:00Z", { kind: "EXPLORE", check_id: "x", graph_version: 1 }),
      graphEvent("PUBLISHED", { at: "2026-12-10T16:00:00Z" }),
    ]

    expect(versionCheckIds({ events, version: 1 })).toEqual(["new", "old"])
  })
})
