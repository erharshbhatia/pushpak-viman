// @vitest-environment jsdom
/**
 * The diff page's header and change list (pages/diff): the two pickers, the marks, the plain
 * changes with their wording, a click that focuses a card, the developer details and no
 * differences. The canvas and the real engine are covered by tests/e2e/diff.spec.ts and
 * flow-views.spec.ts.
 */
import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"

import { diffDocuments } from "@/entities/flow/model/diff"
import { plainChanges } from "@/pages/diff/model/plainDiff"
import { ChangeList } from "@/pages/diff/ui/ChangeList"
import { DiffHeader } from "@/pages/diff/ui/DiffHeader"
import type { JsonObject } from "@/shared/lib/json"

import { optionNames, pickOption } from "./support/select"

afterEach(() => {
  cleanup()
})

const BEFORE: JsonObject = {
  graph: { id: "help_topics", version: 1 },
  nodes: {
    ask: { type: "COLLECT", title: "Ask the question", next: "done" },
    old_end: { type: "COMPLETE", title: "Done not resolved" },
    done: { type: "COMPLETE", title: "Done" },
  },
  responses: { ask: { text: { en: { default: "What is it?" } } } },
}

const AFTER: JsonObject = {
  graph: { id: "help_topics", version: 2 },
  nodes: {
    ask: { type: "COLLECT", title: "Ask the question", next: "done" },
    sorry: { type: "INFORM", title: "Sla apology", next: "done" },
    done: { type: "COMPLETE", title: "Done" },
  },
  responses: { ask: { text: { en: { default: "What would you like to know?" } } } },
}

function renderList(a: JsonObject, b: JsonObject, onFocus = vi.fn()) {
  const diff = diffDocuments({ a, b })

  render(
    <ChangeList
      diff={diff}
      changes={plainChanges({ diff, a, b })}
      a={a}
      b={b}
      aLabel="version 1"
      bLabel="version 2"
      selected={null}
      onFocus={onFocus}
    />,
  )

  return onFocus
}

describe("Diff page", () => {
  it("names the comparison and offers both sides, the draft and the marks", async () => {
    const onPick = vi.fn()

    render(
      <MemoryRouter>
        <DiffHeader
          graphId="help_topics"
          title="FAQs"
          pick={{ a: 1, b: 2, versions: [2, 1], offerDraft: true, onPick }}
          marks
        />
      </MemoryRouter>,
    )

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("FAQs · What changed")
    const pickers = screen.getByTestId("diff-pickers")

    expect(await optionNames(within(pickers).getByLabelText("Diff from"))).toEqual([
      "Version 2",
      "Version 1",
    ])
    expect(await optionNames(within(pickers).getByLabelText("Diff to"))).toEqual([
      "Your draft",
      "Version 2",
      "Version 1",
    ])
    await pickOption(within(pickers).getByLabelText("Diff to"), "Your draft")
    expect(onPick).toHaveBeenCalledWith({ b: "draft" })
    expect(screen.getByTestId("diff-legend").textContent).toBe("+Added−Removed~Changed")
    expect(screen.getByRole("link", { name: "All versions" }).getAttribute("href")).toBe(
      "/graphs/help_topics",
    )
  })

  it("lists the changes in words, with the message wording, and focuses a card", async () => {
    const onFocus = renderList(BEFORE, AFTER)
    const plain = screen.getAllByTestId("plain-change")

    expect(screen.getByTestId("diff-summary").textContent).toBe(
      "3 changes from version 1 to version 2",
    )
    expect(plain.map((li) => li.dataset.kind)).toEqual(["removed", "added", "changed"])
    expect(screen.getByTestId("wording-before").textContent).toBe("Before:What is it?")
    expect(screen.getByTestId("wording-after").textContent).toBe(
      "After:What would you like to know?",
    )
    await userEvent.click(screen.getByRole("button", { name: "Added ‘Sla apology’" }))
    expect(onFocus).toHaveBeenCalledWith("sorry")
    expect(screen.getByTestId("diff-counts").textContent).toBe(
      "Nodes +1 −1 ~0 · edges +0 −0 ~0 · 2 sections changed",
    )
    expect(screen.getAllByTestId("node-change").map((li) => li.textContent)).toEqual([
      "−old_endCOMPLETE",
      "+sorryINFORM",
    ])
  })

  it("says when the two sides are the same", () => {
    renderList(BEFORE, BEFORE)

    expect(screen.getByTestId("no-changes").textContent).toBe(
      "No differences between version 1 and version 2.",
    )
    expect(screen.queryByTestId("change-list")).toBeNull()
  })
})
