import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it, vi } from "vitest"

import { loadRecording, recordedStartOf, saveRecording } from "@/entities/scenario/model/recording"
import { scenarioFromChat, type ChatForTest } from "@/features/test-from-chat"
import { whatItChecks } from "@/pages/chat/model/save-as-test"
import { jsonFallbacks, put, scenarioOwnFits } from "@/pages/draft/model/tests/forms"
import { ScenarioInputs } from "@/pages/draft/ui/tests/ScenarioInputs"
import type { PreviewCreate } from "@/shared/api/builder/dto"
import { canonical, type JsonObject } from "@/shared/lib/json"

const spec: JsonObject = {
  graph: { id: "part", kind: "SUBGRAPH" },
  interface: {
    inputs: {
      phase: { type: "enum[GREETING, CONTEXT]", required: true },
      account_label: { type: "string", required: false },
      accounts: { type: "list<gpucloud.Account>", required: false },
      confirmed: { type: "bool", required: false },
    },
  },
}
const account: JsonObject = {
  account_type: "LT",
  account_id: "AK-1001",
  masked_name: "A***",
  profile_status: "SUCCESS",
}
const scenario: JsonObject = {
  id: "standalone",
  title: "Standalone",
  input: {
    phase: "CONTEXT",
    accounts: [account],
    account_label: "  Masked label  ",
    confirmed: false,
    extra: { keep: [1, null] },
  },
  script: [{ expect: { status: "COMPLETED" } }],
  assert: { outcome: "CONTEXT_READY" },
}
const chat: ChatForTest = {
  name: "Choose an account",
  existing: [],
  channel: "web",
  fixture: null,
  userKey: null,
  standalone: true,
  inputs: { accounts: [account] },
  opening: ["re1c:intent:PREVIEW_SUBGRAPH"],
  actions: [{ kind: "taps", button: "account-1", label: "Masked account" }],
  ending: { status: "COMPLETED", cursor: null, outcome: "SELECTED", writes: {} },
  spec,
}

describe("standalone scenario forms", () => {
  it("renders typed input controls and keeps complex/unknown values without whole-scenario JSON fallback", () => {
    expect(jsonFallbacks(scenario)).toEqual([])
    const html = renderToStaticMarkup(
      createElement(ScenarioInputs, { spec, value: scenario.input, onChange: () => {} }),
    )

    expect(html).not.toContain("The fields cannot show this scenario")
    expect(html).toContain('aria-label="Input phase"')
    expect(html).toContain('aria-label="Input account_label"')
    expect(html).toContain("  Masked label  ")
    expect(html).toContain('aria-label="Input accounts JSON"')
    expect(html).toContain('aria-label="Input confirmed"')
    expect(html).toContain('aria-label="Input extra JSON"')
    expect(canonical(scenario.input)).toContain('"keep":[1,null]')
  })

  it("round-trips inputs when other fields change and distinguishes caller mode from an empty input object", () => {
    const changed = put({ object: scenario, key: "title", value: "Renamed" })

    expect(changed.input).toEqual(scenario.input)
    expect(scenarioOwnFits({ ...scenario, input: {} })).toBe(true)
    expect(scenarioOwnFits({ ...scenario, input: null })).toBe(true)
    expect(scenarioOwnFits(put({ object: scenario, key: "input", value: undefined }))).toBe(true)
    expect(put({ object: scenario, key: "input", value: undefined })).not.toHaveProperty("input")
    expect(put({ object: scenario, key: "input", value: {} })).toHaveProperty("input", {})

    for (const bad of [[], "bad", 1, true])
      expect(scenarioOwnFits({ ...scenario, input: bad })).toBe(false)

    expect(jsonFallbacks({ ...scenario, unknown: 1 })).toEqual(["scenario"])
  })
})

describe("saving standalone preview conversations", () => {
  it("saves original typed inputs and only removes the synthetic opening, retaining real messages and taps", () => {
    const built = scenarioFromChat({ ...chat, opening: [...chat.opening, "A real opening"] })

    expect(built).toMatchObject({
      ok: true,
      scenario: {
        input: { accounts: [account] },
        script: [{ user: "A real opening" }, { user: { button: "account-1" } }],
        assert: { outcome: "SELECTED" },
      },
    })

    if (!built.ok) throw new Error("expected a scenario")

    expect(built.scenario.input).not.toBe(chat.inputs)
    expect(jsonFallbacks(built.scenario)).toEqual([])
  })

  it("preserves explicit empty inputs and produces a check for an actionless completed subgraph", () => {
    const built = scenarioFromChat({
      ...chat,
      inputs: {},
      actions: [],
      ending: { ...chat.ending, outcome: "GREETED" },
    })

    expect(built).toMatchObject({
      ok: true,
      scenario: {
        input: {},
        script: [{ expect: { status: "COMPLETED" } }],
        assert: { outcome: "GREETED" },
      },
    })
    const waiting = scenarioFromChat({
      ...chat,
      actions: [],
      ending: { status: "AWAITING_INPUT", cursor: "part/ask", outcome: null, writes: {} },
    })

    expect(waiting.ok && waiting.scenario.script).toEqual([
      { expect: { status: "AWAITING_INPUT", cursor: "part/ask" } },
    ])
    expect(
      whatItChecks({ actions: [], ending: chat.ending, nameOf: undefined, standalone: true })
        .replays,
    ).toBe("0 customer messages")
  })

  it("keeps root and via-caller starts, without attaching standalone inputs", () => {
    const built = scenarioFromChat({
      ...chat,
      standalone: false,
      opening: ["re1c:intent:RESTART_INSTANCE"],
    })

    expect(built.ok && built.scenario.script).toEqual([
      { user: { button: "re1c:intent:RESTART_INSTANCE" } },
      { user: { button: "account-1" } },
    ])
    expect(built.ok && built.scenario).not.toHaveProperty("input")
    const request: PreviewCreate = {
      target: { kind: "draft", graph_id: "part" },
      channel: "web",
      inputs: {},
      via: { caller: "root@1" },
    }

    expect(recordedStartOf(request)).not.toHaveProperty("inputs")
    expect(
      scenarioFromChat({
        ...chat,
        standalone: false,
        opening: [],
        actions: [],
        ending: { status: "AWAITING_INPUT", cursor: "ask", outcome: null, writes: {} },
      }),
    ).toMatchObject({ ok: false })
  })

  it("persists the input snapshot across reload, including an empty object", () => {
    const stored = new Map<string, string>()
    const storage = {
      getItem: (key: string) => stored.get(key) ?? null,
      setItem: (key: string, value: string) => stored.set(key, value),
    }

    vi.stubGlobal("window", { localStorage: storage, sessionStorage: storage })

    try {
      const snapshots: JsonObject[] = [{}, { accounts: [account] }]

      for (const inputs of snapshots) {
        const request: PreviewCreate = {
          target: { kind: "draft", graph_id: "part" },
          channel: "web",
          inputs,
        }
        const start = recordedStartOf(request)

        saveRecording("preview", { start, actions: [] })
        expect(loadRecording("preview")?.start.inputs).toEqual(inputs)
        expect(start.inputs).not.toBe(inputs)
      }
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it("refuses legacy/resumed standalone previews with unknown inputs instead of guessing an empty object", () => {
    const built = scenarioFromChat({ ...chat, inputs: undefined })

    expect(built.ok).toBe(false)

    if (!built.ok) expect(built.reason).toContain("Restart the test chat")
  })
})
