// @vitest-environment jsdom
/**
 * Accepting a suggested test on a draft that changed meanwhile (pages/draft/ui/tests/
 * SuggestedTests): the 409 alert offers "Reload the draft", and it stays until the reloaded
 * draft has arrived.
 */
import { cleanup, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { DraftSaveContext, type DraftSaveSeam } from "@/pages/draft/model/draft-session"
import { SuggestedTests } from "@/pages/draft/ui/tests/SuggestedTests"
import type { DraftWithEtag, Suggestion } from "@/shared/api/builder/dto"

import { fakeFetch, json, problem, renderWithApi } from "./support/render"

afterEach(() => {
  cleanup()
})

const draft: DraftWithEtag = {
  etag: '"1"',
  draft: {
    graph_id: "g",
    kind: "ROOT",
    revision: 1,
    base_version: null,
    spec: { nodes: {} },
    layout: null,
    scenarios: [],
    created_at: "today",
    created_by: "local",
    updated_at: "today",
    updated_by: "local",
  },
}

const suggestion: Suggestion = {
  id: "s1",
  graph_id: "g",
  draft_revision: 1,
  path_id: "p1",
  criterion: "EDGES",
  scenario: { id: "G1", script: [] },
  fixture_ref: null,
  status: "NEW",
  reason: null,
  needs_model: false,
}

/** The draft editor's session for `draft`, with nothing unsaved; it reloads with `reload`. */
function sessionOf(reload: () => Promise<void>): DraftSaveSeam {
  return {
    graphId: "g",
    working: { spec: draft.draft.spec, scenarios: draft.draft.scenarios },
    dirty: false,
    edit: vi.fn(),
    savePatch: vi.fn(),
    reload,
  }
}

/** The suggested tests inside the draft editor, whose session reloads the draft with `reload`. */
function renderSuggestions(reload: () => Promise<void>) {
  const session = sessionOf(reload)
  // Someone else saved the draft: accepting with the shown revision is refused.
  const { fetch } = fakeFetch(({ method, path }) => {
    if (method === "GET" && path === "/drafts/g/suggestions") return json([suggestion])

    if (method === "POST" && path === "/suggestions/s1:accept")
      return problem(409, "CONFLICT", "stale draft")

    return null
  })

  renderWithApi(
    <DraftSaveContext.Provider value={session}>
      <SuggestedTests graphId="g" draft={draft} />
    </DraftSaveContext.Provider>,
    { fetch },
  )
}

describe("suggestion conflict reload", () => {
  it("clears the stale accept alert only after the new draft loads", async () => {
    let finish!: () => void
    const reload = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve
        }),
    )
    const stale = "This draft changed. Your suggestion was not added."

    renderSuggestions(reload)
    await userEvent.click(await screen.findByRole("button", { name: "Accept" }))
    await userEvent.click(await screen.findByRole("button", { name: "Reload the draft" }))
    expect(reload).toHaveBeenCalledOnce()
    expect(screen.getByRole("alert").textContent).toContain(stale)
    finish()
    await waitFor(() => expect(screen.queryByText(stale)).toBeNull())
    expect(screen.queryByRole("button", { name: "Reload the draft" })).toBeNull()
  })
})
