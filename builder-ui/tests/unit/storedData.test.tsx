// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { parseRecording } from "@/entities/scenario/model/recording"
import { parseDraftStore } from "@/pages/draft/model/editors/edges/branch-model"
import { Section } from "@/pages/draft/ui/tests/Section"

const START = { channel: "web", fixture: null, userKey: "u1", intent: null }
const withActions = (actions: unknown[]) => JSON.stringify({ start: START, actions })

afterEach(() => {
  cleanup()
  localStorage.clear()
})

describe("stored data read back", () => {
  it("keeps a well-formed recording", () => {
    const stored = parseRecording(
      JSON.stringify({
        start: START,
        actions: [
          { kind: "says", text: "hi" },
          { kind: "clock", advance: "1h" },
        ],
      }),
    )

    expect(stored).toEqual({
      kind: "kept",
      recording: {
        start: START,
        actions: [
          { kind: "says", text: "hi" },
          { kind: "clock", advance: "1h" },
        ],
      },
    })
  })

  it("drops a recording with a malformed start or action instead of replaying it", () => {
    expect(parseRecording(withActions([{ kind: "says" }])).kind).toBe("none")
    expect(parseRecording(withActions([{ kind: "dance" }])).kind).toBe("none")
    expect(parseRecording(withActions([null])).kind).toBe("none")
    expect(parseRecording(JSON.stringify({ start: { channel: 7 }, actions: [] })).kind).toBe("none")
    expect(parseRecording(JSON.stringify({ start: true, actions: [] })).kind).toBe("none")
  })

  it("keeps stored unfinished BRANCH conditions and drops malformed entries", () => {
    const stored = JSON.stringify({
      "g/n1": [{ when: "x > 1" }, { when: "y" }],
      "g/n2": [{ when: 3 }, null, "z", { when: "kept" }],
      "g/n3": "not a list",
    })

    expect(parseDraftStore(stored)).toEqual({
      "g/n1": [{ when: "x > 1" }, { when: "y" }],
      "g/n2": [{ when: "kept" }],
    })

    for (const junk of ["null", "[1,2]", '"text"', "7"]) expect(parseDraftStore(junk)).toEqual({})

    expect(() => parseDraftStore("{")).toThrow(SyntaxError)
  })

  it("opens the Tests tab sections whatever is stored for them", () => {
    for (const stored of ["null", "[1,2]", '"text"', '{"coverage":"yes"}', "{"]) {
      localStorage.setItem("builder.tests.sections", stored)
      render(
        <Section id="coverage" title="Coverage">
          inside
        </Section>,
      )
      expect(screen.getByTestId("section-coverage")).toBeTruthy()
      cleanup()
    }
  })
})
