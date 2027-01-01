/**
 * Which lines the canvas draws: endings in the lane with every line into
 * them a chip, loops as chips, a step reached from more than two places with one drawn line in,
 * and the main path.
 */
import { describe, expect, it } from "vitest"

import { isFailureEnding, isFailureLabel, mainPath } from "@/entities/flow/model/spine"

const node = (id: string, type = "SET", outcome?: string) => ({ id, type, outcome })
const edge = (source: string, target: string, label = "next") => ({
  id: `${source}--${label}--0`,
  source,
  target,
  label,
})

const secondExitLast = (e: { label: string }) => (e.label === "second" ? 1 : 0)

const oneExitFirst = (e: { label: string }) => (e.label === "one" ? 0 : 1)

describe("the main path (spine)", () => {
  it("reads exits and outcomes as going well or not", () => {
    for (const label of [
      "error",
      "timeout",
      "no",
      "failed",
      "NOT_IDENTIFIED",
      "business_error.NOT_FOUND",
      "default",
    ])
      expect(isFailureLabel(label), label).toBe(true)

    for (const label of ["next", "yes", "confirmed", "IDENTIFIED", "RESTARTED", "choice.instance"])
      expect(isFailureLabel(label), label).toBe(false)

    expect(isFailureEnding({ id: "x", type: "COMPLETE", outcome: "NOT_RESTARTED" })).toBe(true)
    expect(isFailureEnding({ id: "x", type: "COMPLETE", outcome: "RESTARTED" })).toBe(false)
    expect(isFailureEnding({ id: "x", type: "HANDOFF" })).toBe(true)
  })

  it("follows the success-like exit, and prefers the way to a good ending", () => {
    const nodes = [
      node("start"),
      node("ask", "CONFIRM"),
      node("locked"),
      node("restart"),
      node("fail", "COMPLETE", "NOT_RESTARTED"),
      node("restarted", "COMPLETE", "RESTARTED"),
    ]
    const edges = [
      edge("start", "ask"),
      edge("ask", "restart", "yes"),
      edge("ask", "fail", "no"),
      // The first case leads to a failure; the main path takes the second.
      edge("restart", "locked", "first"),
      edge("restart", "restarted", "second"),
      edge("locked", "fail"),
    ]

    expect(mainPath({ nodes, edges, entry: "start", rankOf: secondExitLast }).nodes).toEqual([
      "start",
      "ask",
      "restart",
      "restarted",
    ])
  })

  it("takes the first exit in business order when nothing else decides", () => {
    const nodes = [node("s"), node("a"), node("b"), node("end", "COMPLETE", "DONE")]
    const edges = [edge("s", "a", "one"), edge("s", "b", "two"), edge("a", "end"), edge("b", "end")]

    expect(mainPath({ nodes, edges, entry: "s", rankOf: oneExitFirst }).nodes).toEqual([
      "s",
      "a",
      "end",
    ])
  })

  it("never follows a loop, and is empty without an entry", () => {
    const nodes = [node("a"), node("b")]
    const edges = [edge("a", "b"), edge("b", "a", "again")]

    expect(mainPath({ nodes, edges, entry: "a" }).nodes).toEqual(["a", "b"])
    expect(mainPath({ nodes, edges, entry: null }).nodes).toEqual([])
  })
})
