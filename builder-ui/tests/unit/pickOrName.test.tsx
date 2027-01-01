// @vitest-environment jsdom
/**
 * Picking another choice while the stored one is not in the list: the unlisted choice leaves the
 * list with the pick, and the pick must stay (Base UI would put back the field's first value).
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { useState } from "react"
import { afterEach, expect, it } from "vitest"

import { PickOrName } from "@/pages/draft/ui/editors/widgets/PickOrName"

import { pickOption } from "./support/select"

afterEach(cleanup)

const TEAMS = [
  { value: "operations", label: "Operations" },
  { value: "support", label: "Support" },
]

function Field() {
  const [team, setTeam] = useState("operations")

  return (
    <>
      <PickOrName
        id="team"
        value={team}
        options={TEAMS}
        otherLabel={null}
        placeholder=""
        testId="team"
        onChange={setTeam}
      />
      <button type="button" onClick={() => setTeam("elsewhere")}>
        Changed elsewhere
      </button>
      <output data-testid="stored">{team}</output>
    </>
  )
}

it("keeps the picked choice when the unlisted one leaves the list", async () => {
  render(<Field />)
  await pickOption(screen.getByTestId("team"), "Support")
  await pickOption(screen.getByTestId("team"), "Operations")
  fireEvent.click(screen.getByRole("button", { name: "Changed elsewhere" }))
  await pickOption(screen.getByTestId("team"), "Support")
  await new Promise((resolve) => setTimeout(resolve, 100))

  expect(screen.getByTestId("stored").textContent).toBe("support")
})
