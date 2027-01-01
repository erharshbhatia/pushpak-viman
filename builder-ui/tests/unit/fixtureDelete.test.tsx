// @vitest-environment jsdom
/**
 * Deleting a test customer (pages/draft/ui/tests/TestCustomers) sends the revision the list shows
 * as `If-Match`, never a freshly read one, so a customer someone else changed is refused (409)
 * and the page says to reload.
 */
import { cleanup, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it } from "vitest"

import { TestCustomers } from "@/pages/draft/ui/tests/TestCustomers"
import type { Fixture } from "@/shared/api/builder/dto"

import { fakeFetch, json, problem, renderWithApi, type FetchCall } from "./support/render"

afterEach(() => {
  cleanup()
})

const fixture: Fixture = {
  id: "customer",
  revision: 1,
  base: null,
  data: {},
  covers: [],
  origin: "HAND",
  created_by: "local",
}

/** The customers page; the stored customer has moved on to revision 2 since the list was read. */
function renderCustomers(deleted: (call: FetchCall) => Response) {
  const { fetch, calls } = fakeFetch((call) => {
    if (call.method === "DELETE" && call.path === "/fixtures/customer") return deleted(call)

    if (call.path === "/fixtures") return json({ items: [fixture], next_cursor: null })

    if (call.path === "/fixtures/customer")
      return json({ ...fixture, revision: 2 }, { etag: '"2"' })

    return null
  })

  renderWithApi(<TestCustomers />, { fetch })

  return calls
}

/** Asks to delete the listed customer and confirms. */
async function deleteListed() {
  await userEvent.click(await screen.findByRole("button", { name: "Delete…" }))
  await userEvent.click(screen.getByRole("button", { name: "Yes, delete" }))
}

describe("customer deletion concurrency", () => {
  it("refuses to delete a concurrently edited customer using the displayed revision", async () => {
    const calls = renderCustomers(({ headers }) =>
      headers.get("If-Match") === '"1"'
        ? problem(409, "CONFLICT", "Customer changed")
        : new Response(null, { status: 204 }),
    )

    await deleteListed()
    const shown = await screen.findByText("Could not delete the customer; reload after a conflict")

    expect(shown.closest('[role="alert"]')?.textContent).toContain(
      "Customer changed (409 CONFLICT)",
    )
    expect(calls.some((c) => c.method === "GET" && c.path === "/fixtures/customer")).toBe(false)
    expect(
      calls.filter((c) => c.method === "DELETE").map((c) => [c.path, c.headers.get("If-Match")]),
    ).toEqual([["/fixtures/customer", '"1"']])
  })

  it("deletes an unchanged customer with the displayed revision", async () => {
    const calls = renderCustomers(() => new Response(null, { status: 204 }))

    await deleteListed()
    await waitFor(() => expect(screen.queryByText("Delete this test customer?")).toBeNull())
    expect(screen.queryByText(/Could not delete the customer/)).toBeNull()
    expect(
      calls.filter((c) => c.method === "DELETE").map((c) => [c.path, c.headers.get("If-Match")]),
    ).toEqual([["/fixtures/customer", '"1"']])
  })
})
