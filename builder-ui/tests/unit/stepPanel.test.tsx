// @vitest-environment jsdom
/**
 * The version view's step panel (pages/view): the page's only read-out of a step. With the flow
 * canvas's facts it tags a way out that loops back (as the canvas's drawer did) and marks an
 * ending; its steps open on the canvas; the back link returns to the version's facts.
 */
import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { NO_VOCABULARY } from "@/entities/flow/model/story"
import { buildModel } from "@/features/flow-canvas/model/flow-model"
import { StepPanel } from "@/pages/view/ui/StepPanel"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonValue } from "@/shared/lib/json"

import restartInstance from "../fixtures/graphs/restart_instance@1.json"
import { renderWithApi } from "./support/render"

afterEach(() => {
  cleanup()
})

/** A fixture step with a way out that loops back, and the canvas model it comes from. */
function loopingStep() {
  // jsdom has no file URLs for the fixtures helper; the fixture is imported as JSON instead.
  // A round trip through JSON text gives the fixture's spec as plain JSON values.
  const parsed: JsonValue = JSON.parse(JSON.stringify(restartInstance))
  const spec = asObject(asObject(parsed).spec)
  const model = buildModel({
    spec,
    vocabulary: NO_VOCABULARY,
    options: { showAll: false, rows: 1 },
  })

  for (const [stepId, exits] of model.exits) {
    const loop = exits.find((e) => e.loop)

    if (loop) return { spec, model, stepId, loop }
  }

  throw new Error("restart instance has no loop")
}

function renderPanel(props: Parameters<typeof StepPanel>[0]) {
  // The catalog never answers here: the panel reads in plain words without it.
  renderWithApi(<StepPanel {...props} />)
}

describe("Step panel", () => {
  it("tags the way out that loops back, opens its step, and goes back to the facts", async () => {
    const { spec, model, stepId, loop } = loopingStep()
    const onFocus = vi.fn()
    const onBack = vi.fn()

    renderPanel({
      nodeId: stepId,
      spec,
      back: "x@1",
      onBack,
      onFocus,
      facts: { exits: model.exits, spine: model.spine, endings: model.endings },
    })
    const panel = screen.getByTestId("node-panel")

    expect(panel.dataset.nodeId).toBe(stepId)
    expect(within(panel).getByRole("heading", { name: "What it does" })).toBeTruthy()
    const row = defined(
      within(screen.getByTestId("next"))
        .getAllByRole("listitem")
        .find((li) => li.textContent?.includes("↺ loop")),
      "loop exit item",
    )

    expect(within(row).getByTestId("exit-words").textContent).toBe(loop.words)
    await userEvent.click(within(row).getByRole("button"))
    expect(onFocus).toHaveBeenCalledWith(loop.target)
    await userEvent.click(screen.getByRole("button", { name: "x@1" }))
    expect(onBack).toHaveBeenCalled()
  })

  it("shows no canvas tags on the old canvas, which has no such facts", () => {
    const { spec, stepId } = loopingStep()

    renderPanel({
      nodeId: stepId,
      spec,
      back: "x@1",
      onBack: vi.fn(),
      onFocus: vi.fn(),
      facts: null,
    })
    expect(screen.getByTestId("next").textContent).not.toContain("↺ loop")
  })
})
