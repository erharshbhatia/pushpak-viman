import { describe, expect, it } from "vitest"

import { lastChange, listStatus } from "@/pages/library/model/filter"

const v = (
  version: number,
  published_at: string,
  status: "PUBLISHED" | "RETIRED" = "PUBLISHED",
) => ({
  version,
  status,
  published_at,
  published_by: "asha",
})

describe("workflow list status", () => {
  it("says live with the version for a customer workflow, else not live", () => {
    expect(listStatus({ kind: "ROOT", active: 2, versions: [v(1, "a"), v(2, "b")] })).toEqual({
      label: "Live · version 2",
      tone: "on",
    })
    expect(listStatus({ kind: "ROOT", active: null, versions: [v(1, "a")] }).label).toBe("Not live")
  })

  it("says ready to use with the newest published version for a reusable part", () => {
    expect(
      listStatus({
        kind: "SUBGRAPH",
        active: null,
        versions: [v(1, "a"), v(3, "c"), v(4, "d", "RETIRED")],
      }).label,
    ).toBe("Ready to use · version 3")
    expect(listStatus({ kind: "SUBGRAPH", active: null, versions: [] })).toEqual({
      label: "Not ready yet",
      tone: "off",
    })
  })
})

describe("last change", () => {
  it("is the newest of the saved changes and the newest version", () => {
    const versions = [v(1, "2026-11-20T10:00:00Z"), v(2, "2026-11-22T10:00:00Z")]

    expect(lastChange({ versions })).toEqual({ at: "2026-11-22T10:00:00Z", by: "asha" })
    expect(
      lastChange({ versions }, { updated_at: "2026-11-23T09:00:00Z", updated_by: "ravi" }),
    ).toEqual({
      at: "2026-11-23T09:00:00Z",
      by: "ravi",
    })
    expect(lastChange({ versions: [] })).toBeNull()
  })
})
