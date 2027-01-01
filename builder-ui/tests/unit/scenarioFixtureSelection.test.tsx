// @vitest-environment jsdom
/**
 * Choosing a scenario's test customer (pages/draft/ui/tests/FixturePicker, ScenarioEditor): stored
 * customers are written as references, the list falls back to the workflow's fixtures without
 * preview options, and picking another customer moves the contact to one of its numbers.
 */
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { ScenarioFixture } from "@/entities/scenario/model/fixture"
import {
  EMPTY_WORLD,
  ScenarioWorldProvider,
  type ScenarioWorld,
} from "@/pages/draft/model/tests/world"
import { FixturePicker } from "@/pages/draft/ui/tests/FixturePicker"
import { ScenarioEditor } from "@/pages/draft/ui/tests/ScenarioEditor"
import type { PreviewOptions } from "@/shared/api/builder/dto"
import type { JsonObject } from "@/shared/lib/json"

import { renderWithApi } from "./support/render"
import { optionNames, pickOption } from "./support/select"

afterEach(() => {
  cleanup()
})

/** The preview options engine-api sends when preview worlds are configured. */
const OPTIONS: PreviewOptions = {
  configured: true,
  model_configured: false,
  channels: ["CLI"],
  fixtures: [
    { id: "old", title: "Old customer" },
    { id: "new", title: "New customer" },
  ],
  customers: [{ fixture: "new", user_key: "222", label: "New customer's number" }],
  event_sources: [],
  limits: { ttl_s: 600, max_sessions: 5, max_turns: 50 },
}

/** A world with the fixtures `old` and `new`, with or without preview options. */
const world = (options: PreviewOptions | null): ScenarioWorld => ({
  ...EMPTY_WORLD,
  fixtures: ["old", "new"],
  options,
})

/** The scenario editor for `scenario`, in `value`'s world. */
function renderEditor(
  scenario: JsonObject,
  value: ScenarioWorld,
  onChange: (next: JsonObject) => void = vi.fn(),
) {
  renderWithApi(
    <ScenarioWorldProvider value={value}>
      <ScenarioEditor
        scenario={scenario}
        index={0}
        onChange={onChange}
        onRemove={vi.fn()}
        diagnostics={[]}
      />
    </ScenarioWorldProvider>,
  )
}

/** The names the test-customer select offers, its empty choice first. */
const offered = () => optionNames(screen.getByRole("combobox", { name: "fixture" }))

describe("scenario customer selection", () => {
  it("writes stored customers as references and packaged customers as ids", async () => {
    const onChange = vi.fn()

    render(
      <FixturePicker
        value={null}
        options={[{ value: "stored" }, { value: "packaged" }]}
        storedIds={["stored"]}
        onChange={onChange}
      />,
    )
    const select = screen.getByRole("combobox", { name: "fixture" })

    await pickOption(select, "stored")
    expect(onChange).toHaveBeenLastCalledWith({ ref: "stored" })
    await pickOption(select, "packaged")
    expect(onChange).toHaveBeenLastCalledWith("packaged")
  })
  it("offers stored fixtures when preview options are unavailable", async () => {
    renderEditor({ id: "test", script: [] }, world(null))

    expect(await offered()).toEqual(["— none —", "Old", "New"])
  })
  it.each<[ScenarioFixture, ScenarioFixture]>([
    ["old", "new"],
    [
      { base: "old", patch: { gpus: 2 } },
      { base: "new", patch: { gpus: 2 } },
    ],
  ])("from %j, picks %j and updates the contact without losing the patch", async (from, value) => {
    const onChange = vi.fn()

    renderEditor(
      { id: "test", fixture: from, contact: { mobile: "111", channel: "CLI" }, script: [] },
      world(OPTIONS),
      onChange,
    )
    await pickOption(screen.getByRole("combobox", { name: "fixture" }), "New customer")
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ fixture: value, contact: { mobile: "222", channel: "CLI" } }),
    )
  })
})
