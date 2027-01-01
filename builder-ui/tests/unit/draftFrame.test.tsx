// @vitest-environment jsdom
/**
 * The draft editor frame's own pieces (pages/draft/ui): the findings list, the two questions it
 * asks, and the "Start from" segments on the New workflow page. The session, the tabs and the
 * real engine are covered by draftSession tests and tests/e2e/draft.spec.ts, first-run.spec.ts.
 */
import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { DiscardDialog, LeaveGuard } from "@/pages/draft/ui/DraftDialogs"
import { StartFromPicker } from "@/pages/draft/ui/StartFromPicker"
import { ValidationList } from "@/pages/draft/ui/ValidationList"
import type { Diagnostic, GraphOverview } from "@/shared/api/builder/dto"

import { pickOption } from "./support/select"

afterEach(() => {
  cleanup()
})

const FINDINGS: Diagnostic[] = [
  {
    code: "V010",
    severity: "error",
    message: "edge points at a missing node",
    yaml_path: "nodes.ask_pin.next",
  },
  {
    code: "V013",
    severity: "warning",
    message: "no phrases",
    yaml_path: "intents",
  },
]

describe("Draft editor frame", () => {
  it("groups findings, the workflow first, and each one opens what it is about", async () => {
    const onOpenNode = vi.fn()
    const onOpenSettings = vi.fn()

    render(
      <ValidationList
        diagnostics={FINDINGS}
        onOpenNode={onOpenNode}
        onOpenSettings={onOpenSettings}
        names={new Map([["ask_pin", "Ask for the pincode"]])}
      />,
    )

    const whole = screen.getByTestId("validation-group-graph")
    const step = screen.getByTestId("validation-group-ask_pin")

    expect(whole.compareDocumentPosition(step) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(step).getByTestId("validation-group-count").textContent).toBe("(1 thing to fix)")
    await userEvent.click(within(step).getByRole("button", { name: "Ask for the pincode" }))
    expect(onOpenNode).toHaveBeenLastCalledWith("ask_pin")
    await userEvent.click(within(step).getByTestId("finding-link"))
    expect(onOpenNode).toHaveBeenCalledTimes(2)
    expect(onOpenNode.mock.lastCall?.[0]).toBe("ask_pin")
    await userEvent.click(within(whole).getByTestId("finding-link"))
    expect(onOpenSettings).toHaveBeenCalledOnce()
  })

  it("asks before discarding, and Cancel keeps the draft", async () => {
    const onClose = vi.fn()
    const onDiscard = vi.fn()

    render(<DiscardDialog open onClose={onClose} onDiscard={onDiscard} />)

    const dialog = screen.getByTestId("discard-confirm")

    expect(dialog.getAttribute("role")).toBe("alertdialog")
    expect(dialog.textContent).toContain("live versions are not touched")
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }))
    expect(onClose).toHaveBeenCalled()
    expect(onDiscard).not.toHaveBeenCalled()
    await userEvent.click(within(dialog).getByRole("button", { name: "Discard" }))
    expect(onDiscard).toHaveBeenCalledOnce()
  })

  it("leaving with unsaved changes offers Stay or Leave without saving", async () => {
    const onStay = vi.fn()
    const onLeave = vi.fn()

    render(<LeaveGuard open onStay={onStay} onLeave={onLeave} />)

    const dialog = screen.getByRole("alertdialog", { name: "Unsaved changes" })

    await userEvent.click(within(dialog).getByRole("button", { name: "Stay" }))
    expect(onStay).toHaveBeenCalledOnce()
    await userEvent.click(within(dialog).getByRole("button", { name: "Leave without saving" }))
    expect(onLeave).toHaveBeenCalledOnce()
  })

  it("starts blank, from a template, or from a copy once a workflow is picked", async () => {
    const onChange = vi.fn()
    const graphs: GraphOverview[] = [
      {
        graph_id: "restart_instance",
        kind: "ROOT",
        title: "Restart an instance",
        versions: [
          {
            version: 1,
            status: "PUBLISHED",
            published_at: "2026-11-21T10:30:00Z",
            published_by: "local",
          },
          {
            version: 2,
            status: "PUBLISHED",
            published_at: "2026-11-21T10:30:00Z",
            published_by: "local",
          },
        ],
        active: 1,
        draft_revision: null,
      },
    ]

    render(<StartFromPicker graphs={graphs} onChange={onChange} />)

    expect(screen.getByRole("button", { name: "Blank" }).getAttribute("aria-pressed")).toBe("true")
    await userEvent.click(screen.getByText("A template"))
    expect(screen.getByTestId("start-from-template").getAttribute("aria-pressed")).toBe("true")
    expect(onChange.mock.lastCall?.[0]).toMatchObject({ from: "template" })
    expect(onChange.mock.lastCall?.[1]).toBe(true)
    await userEvent.click(screen.getByRole("button", { name: "A copy of another workflow" }))
    expect(onChange).toHaveBeenLastCalledWith({ from: "blank" }, false)
    await pickOption(screen.getByLabelText("Workflow to copy"), "Restart an instance")
    expect(onChange).toHaveBeenLastCalledWith(
      { from: "copy", graphId: "restart_instance", version: 1 },
      true,
    )
  })
})
