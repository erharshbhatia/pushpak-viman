/**
 * The test chat's three risks: the Chat page opens on a test chat (never live), a menu start
 * reads in words, and imported tests are kept.
 */
import { describe, expect, it } from "vitest"

import { menuIntent, menuLabel, menuStartWords } from "@/entities/flow/model/menu-start"
import { scenarioFromChat } from "@/features/test-from-chat"
import { scenarioSummary } from "@/features/test-reading"
import { parseGraphDocument } from "@/pages/draft/model/graph/import-document"
import { addTests, parseTests } from "@/pages/draft/model/tests/tests-import"
import { defaultTestTarget, TARGET_KINDS } from "@/shared/config/chat-target"

import { graphOverview, versionSummary } from "./support/dto-factories"
import { objectAt } from "./support/json"

const graph = (
  graph_id: string,
  kind: "ROOT" | "SUBGRAPH",
  active: number | null,
  versions: number[],
) =>
  graphOverview({
    graph_id,
    kind,
    active,
    versions: versions.map((version) => versionSummary(version)),
  })

describe("the Chat page opens on a test chat", () => {
  it("picks the first live workflow, at its live version", () => {
    const graphs = [
      graph("sub", "SUBGRAPH", null, [1]),
      graph("draft_only", "ROOT", null, [1, 2]),
      graph("pay", "ROOT", 3, [1, 2, 3, 4]),
    ]

    expect(defaultTestTarget(graphs)).toEqual({ kind: "version", graphId: "pay", version: 3 })
  })

  it("else the first workflow customers start, at its newest version", () => {
    expect(defaultTestTarget([graph("a", "ROOT", null, [1, 2])])).toEqual({
      kind: "version",
      graphId: "a",
      version: 2,
    })
    expect(defaultTestTarget([])).toBeNull()
  })

  it("offers test chats first, and a draft when nothing is published", () => {
    expect(TARGET_KINDS).toEqual(["version", "draft", "orchestrator"])
    expect(defaultTestTarget([graph("a", "ROOT", null, [])])).toEqual({
      kind: "draft",
      graphId: "a",
    })
  })
})

describe("a menu start reads in words", () => {
  const spec = {
    intents: [{ id: "RESTART_INSTANCE", menu_label: { hi: "रीस्टार्ट", en: "Restart my instance" } }],
  }

  it("knows the code a test chat sends, and nothing else", () => {
    expect(menuIntent("re1c:intent:RESTART_INSTANCE")).toBe("RESTART_INSTANCE")

    for (const typed of [
      "I want to restart my instance",
      "re1c:topic:abc def",
      "re1c:intent:",
      "say re1c:intent:X",
    ])
      expect(menuIntent(typed)).toBeNull()
  })

  it("uses the menu label, English first, else the intent in words", () => {
    expect(menuLabel("RESTART_INSTANCE", spec)).toBe("Restart my instance")
    expect(menuLabel("GPU_PROBLEM", spec)).toBe("Gpu problem")
    expect(menuStartWords("re1c:intent:RESTART_INSTANCE", spec)).toBe(
      "Starts ‘Restart my instance’ from the menu",
    )
  })

  it("in a test summary too; the code typed as words is called out", () => {
    const scenario = {
      script: [{ user: { button: "re1c:intent:RESTART_INSTANCE" } }, { user: "yes please" }],
    }

    expect(scenarioSummary(scenario, { customers: [], spec })).toBe(
      "starts ‘Restart my instance’ from the menu · says ‘yes please’",
    )
    const typed = { script: [{ user: "re1c:intent:RESTART_INSTANCE" }] }

    expect(scenarioSummary(typed, { customers: [], spec })).toBe(
      "types the menu code for ‘Restart my instance’",
    )
  })

  it("Save as test records a menu start as a tap on the menu choice, which runs without AI", () => {
    const built = scenarioFromChat({
      name: "Restarts",
      existing: [],
      channel: "web",
      fixture: null,
      userKey: null,
      opening: ["re1c:intent:RESTART_INSTANCE", "I want a restart"],
      actions: [{ kind: "taps", button: "yes", label: "Yes" }],
      ending: { status: null, cursor: null, outcome: null, writes: {} },
      spec: {},
    })

    expect(built.ok && built.scenario.script).toEqual([
      { user: { button: "re1c:intent:RESTART_INSTANCE" } },
      { user: "I want a restart" },
      { user: { button: "yes" } },
    ])
  })
})

describe("imported tests are kept", () => {
  it("reads an exported tests.yaml, a bare list, and refuses anything else", () => {
    const yaml = "scenarios:\n  - id: P1\n    title: Restarts\n    script:\n      - user: hi\n"

    expect(parseTests(yaml)).toEqual({
      ok: true,
      scenarios: [{ id: "P1", title: "Restarts", script: [{ user: "hi" }] }],
    })
    expect(parseTests('[{"id": "a", "script": []}]')).toMatchObject({ ok: true })

    for (const bad of ["", "graph: {id: x}", "scenarios: []", "scenarios: [1]", "scenarios: [a"])
      expect(parseTests(bad).ok).toBe(false)
  })

  it("adds tests without replacing any: a taken id gets a free one", () => {
    const next = addTests({
      existing: [{ id: "p1", title: "Old" }],
      incoming: [
        { id: "p1", title: "New" },
        { id: "p2", title: "Two" },
      ],
    })

    expect(next.map((s) => objectAt(s).id)).toEqual(["p1", "p1_2", "p2"])
    expect(objectAt(next[0]).title).toBe("Old")
  })

  it("keeps the tests a whole draft or version document carries", () => {
    const doc = JSON.stringify({
      graph_id: "x",
      spec: { graph: { id: "x", kind: "ROOT" } },
      scenarios: [{ id: "a" }],
    })
    const parsed = parseGraphDocument(doc)

    expect(parsed.ok && parsed.scenarios).toEqual([{ id: "a" }])
    const plain = parseGraphDocument("graph: {id: x, kind: ROOT}")

    expect(plain.ok && plain.scenarios).toEqual([])
  })
})
