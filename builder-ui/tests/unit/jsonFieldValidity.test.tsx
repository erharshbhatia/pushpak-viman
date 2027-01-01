// @vitest-environment jsdom
/**
 * The JSON field (pages/draft/ui/tests/JsonField): text that does not parse is never committed, and the
 * field says whether it is valid as the author types.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { JsonField } from "@/pages/draft/ui/tests/JsonField"

afterEach(() => {
  cleanup()
})

describe("JSON field validity", () => {
  it("reports malformed and empty JSON without committing stale data, and recovers", () => {
    const onChange = vi.fn()
    const onValidityChange = vi.fn()

    render(
      <JsonField
        value={{}}
        onChange={onChange}
        ariaLabel="Customer data"
        onValidityChange={onValidityChange}
      />,
    )
    const field = screen.getByLabelText("Customer data")
    const change = (value: string) => fireEvent.change(field, { target: { value } })

    change("{")
    change("")
    expect(onChange).not.toHaveBeenCalled()
    expect(onValidityChange.mock.calls).toEqual([[false], [false]])
    change('{"gpus": 2}')
    expect(onChange).toHaveBeenLastCalledWith({ gpus: 2 })
    expect(onValidityChange).toHaveBeenLastCalledWith(true)
  })
})
