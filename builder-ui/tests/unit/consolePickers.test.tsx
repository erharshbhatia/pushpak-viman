// @vitest-environment jsdom
/** The combobox: behaviour only. */
import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { afterEach, describe, expect, it } from "vitest"

import { defined } from "@/shared/lib/defined"
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxHighlight,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@/shared/ui/combobox"

afterEach(cleanup)

type Agent = { value: string; label: string; canAssign: boolean }
const AGENTS: Agent[] = [
  { value: "robin", label: "Robin Vale", canAssign: true },
  { value: "rowan", label: "Rowan Reed", canAssign: true },
  { value: "aaron", label: "Aaron Pike", canAssign: false },
]

function AgentPicker() {
  const [agent, setAgent] = useState<Agent | null>(null)
  const [query, setQuery] = useState("")

  return (
    <>
      <Combobox
        items={AGENTS}
        value={agent}
        onValueChange={(next: Agent | null) => setAgent(next)}
        inputValue={query}
        onInputValueChange={setQuery}
      >
        <ComboboxInput aria-label="Assign to" />
        <ComboboxContent>
          <ComboboxEmpty>{query && `No agent matches “${query}”`}</ComboboxEmpty>
          <ComboboxList>
            {(item: Agent) => (
              <ComboboxItem
                key={item.value}
                value={item}
                disabled={!item.canAssign}
                trailing={item.canAssign ? undefined : "Can’t assign"}
              >
                <ComboboxHighlight text={item.label} query={query} />
              </ComboboxItem>
            )}
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
      <output data-testid="picked">{agent?.value ?? ""}</output>
    </>
  )
}

describe("Combobox", () => {
  it("filters as you type, bolds the match, and picks a row", async () => {
    const user = userEvent.setup()

    render(<AgentPicker />)
    const input = screen.getByRole("combobox", { name: "Assign to" })

    await user.type(input, "rowa")

    const options = screen.getAllByRole("option")

    expect(options).toHaveLength(1)
    expect(within(defined(options[0], "first option")).getByText("Rowa").className).toContain(
      "font-semibold",
    )

    await user.click(defined(options[0], "first option"))
    expect(screen.getByTestId("picked").textContent).toBe("rowan")
    expect(input).toHaveProperty("value", "Rowan Reed")
  })

  it("shows why a row can’t be picked, and won’t pick it", async () => {
    const user = userEvent.setup()

    render(<AgentPicker />)
    await user.type(screen.getByRole("combobox", { name: "Assign to" }), "aaron")
    const row = screen.getByRole("option", { name: /Aaron Pike/ })

    expect(row.textContent).toContain("Can’t assign")
    expect(row.getAttribute("aria-disabled")).toBe("true")
    await user.click(row)
    expect(screen.getByTestId("picked").textContent).toBe("")
  })

  it("says so when no agent matches", async () => {
    const user = userEvent.setup()

    render(<AgentPicker />)
    await user.type(screen.getByRole("combobox", { name: "Assign to" }), "xyz")
    expect(screen.queryAllByRole("option")).toHaveLength(0)
    expect(screen.getByText("No agent matches “xyz”")).toBeTruthy()
  })
})
