import { describe, expect, it } from "vitest"

import { diagnosticsHighlight } from "@/entities/flow/model/highlight"

describe("diagnosticsHighlight", () => {
  it("marks nodes by their worst finding and ignores non-node paths", () => {
    const marks = diagnosticsHighlight([
      { code: "V010", severity: "warning", message: "unused", yaml_path: "nodes.ask.prompt" },
      { code: "V006", severity: "error", message: "undeclared", yaml_path: "nodes.ask.save_as" },
      { code: "V020", severity: "warning", message: "slow", yaml_path: "nodes.fetch" },
      { code: "V001", severity: "error", message: "bad", yaml_path: "context.x" },
    ])

    expect([...marks.nodes.keys()]).toEqual(["ask", "fetch"])
    expect(marks.nodes.get("ask")).toEqual({
      kind: "error",
      messages: ["V010: unused", "V006: undeclared"],
      findings: { errors: 1, warnings: 1 },
    })
    expect(marks.nodes.get("fetch")?.kind).toBe("warning")
  })
})
