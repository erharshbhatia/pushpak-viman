// @vitest-environment jsdom
/**
 * The test customer form (pages/draft/ui/tests/FixtureEditor): a 422 shows each field's problems
 * beside the field (or the form's, when no field is named) without the conflict advice, a 409
 * gives that advice, and "Covers" keeps what is typed until the save trims it into a list.
 */
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { FixtureEditor } from "@/pages/draft/ui/tests/FixtureEditor"
import type { Diagnostic, Fixture } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

import { fakeFetch, json, problem, renderWithApi } from "./support/render"

afterEach(() => {
  cleanup()
})

const saved: Fixture = {
  id: "saved",
  revision: 1,
  base: null,
  data: {},
  covers: [],
  origin: "HAND",
  created_by: "local",
}

const invalid = (path: string, message: string): Diagnostic => ({
  code: "BAD_REQUEST",
  severity: "error",
  yaml_path: path,
  message,
})

/**
 * The form for a new customer, or for `saved` when editing. Each save is answered by `answer`
 * (an echo of the saved customer by default); the saves' bodies are returned.
 */
function renderForm(editing: boolean, answer: () => Response = () => json(saved)) {
  const saves: string[] = []
  const { fetch } = fakeFetch(({ method, path, body }) => {
    if (method === "GET" && path === "/fixtures/saved") return json(saved, { etag: '"1"' })

    if (method === "POST" || method === "PUT") {
      saves.push(body ?? "")

      return answer()
    }

    return null
  })

  renderWithApi(
    <FixtureEditor {...(editing ? { fixture: saved } : {})} fixtures={[]} onClose={vi.fn()} />,
    { fetch },
  )

  return saves
}

/** Saves, and returns the form's markup once the save has settled and its answer is shown. */
async function savedMarkup(): Promise<string> {
  const before = document.body.innerHTML
  const save = await screen.findByRole<HTMLButtonElement>("button", { name: "Save customer" })

  await userEvent.click(save)
  await waitFor(() => {
    expect(save.disabled).toBe(false)
    expect(document.body.innerHTML).not.toBe(before)
  })

  return document.body.innerHTML
}

describe("customer covers editing", () => {
  it.each([false, true])(
    "renders field validation without conflict instructions (editing=%s)",
    async (editing) => {
      let answer = problem(422, "INVALID", "Invalid request", [
        invalid("body.id", "Invalid ID"),
        invalid("body.base", "Invalid base"),
      ])

      renderForm(editing, () => answer)

      if (!editing) await userEvent.type(screen.getByLabelText("Customer id"), "new_customer")

      const html = await savedMarkup()

      expect(html).toContain('id="fixture-id-errors"')
      expect(html).toContain('aria-describedby="fixture-id-errors"')
      expect(html).toContain('id="fixture-base-errors"')
      expect(html).not.toContain("reload after a conflict")
      answer = problem(422, "INVALID", "Cannot validate customer")
      const general = await savedMarkup()

      expect(general).toContain("Cannot validate customer")
      expect(general).not.toContain("reload after a conflict")
      answer = problem(422, "INVALID", "fixture ids must be short identifiers")
      const fallback = await savedMarkup()

      expect(fallback).toContain('id="fixture-form-errors"')
      expect(fallback).not.toContain('id="fixture-id-errors"')
      expect(fallback).not.toContain("reload after a conflict")
      answer = problem(409, "CONFLICT", "Changed")
      expect(await savedMarkup()).toContain("reload after a conflict")
    },
  )

  it("retains a trailing newline while typing and trims entries only when saving", async () => {
    const saves = renderForm(false)
    const covers = screen.getByLabelText<HTMLTextAreaElement>("Covers (one per line)")

    fireEvent.change(covers, { target: { value: " RESTART_INSTANCE\n" } })
    expect(covers.value).toBe(" RESTART_INSTANCE\n")
    fireEvent.change(covers, { target: { value: " RESTART_INSTANCE\n CHECK_USAGE \n\n" } })
    expect(covers.value).toBe(" RESTART_INSTANCE\n CHECK_USAGE \n\n")
    await userEvent.type(screen.getByLabelText("Customer id"), "new_customer")
    await userEvent.click(screen.getByRole("button", { name: "Save customer" }))
    await waitFor(() => expect(saves).toHaveLength(1))
    expect(JSON.parse(defined(saves[0], "first save"))).toMatchObject({
      covers: ["RESTART_INSTANCE", "CHECK_USAGE"],
    })
  })

  it("saves blank coverage as an empty list", async () => {
    const saves = renderForm(false)

    fireEvent.change(screen.getByLabelText("Covers (one per line)"), {
      target: { value: " \n\n " },
    })
    await userEvent.type(screen.getByLabelText("Customer id"), "new_customer")
    await userEvent.click(screen.getByRole("button", { name: "Save customer" }))
    await waitFor(() => expect(saves).toHaveLength(1))
    expect(JSON.parse(defined(saves[0], "first save"))).toMatchObject({ covers: [] })
  })
})
