// @vitest-environment jsdom
/**
 * The console component library (src/shared/ui): behaviour, not looks.
 */
import { cleanup, render, renderHook, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { CONSOLE_SCOPE_CLASS, useConsoleScope } from "@/shared/hooks/use-console-scope"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { FieldCount, FieldLabel } from "@/shared/ui/field"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe("cn", () => {
  it("lets a later class replace an earlier one, including our own token names", () => {
    expect(cn("h-9", "h-control")).toBe("h-control")
    expect(cn("font-regular", "font-semibold")).toBe("font-semibold")
    expect(cn("leading-sm", "leading-md")).toBe("leading-md")
    expect(cn("tracking-snug", "tracking-tight")).toBe("tracking-tight")
    expect(cn("w-64", "w-sidebar")).toBe("w-sidebar")
  })

  it("keeps classes that set different things", () => {
    expect(cn("text-md", "text-primary")).toBe("text-md text-primary")
    expect(cn("p-4", "px-control")).toBe("p-4 px-control")
  })
})

describe("useConsoleScope", () => {
  it("turns on the console look while mounted and off again after", () => {
    const { unmount } = renderHook(() => useConsoleScope())

    expect(document.documentElement.classList.contains(CONSOLE_SCOPE_CLASS)).toBe(true)
    unmount()
    expect(document.documentElement.classList.contains(CONSOLE_SCOPE_CLASS)).toBe(false)
  })
})

describe("Button", () => {
  it("blocks clicks and says it is busy while loading", async () => {
    const onClick = vi.fn()

    render(
      <Button loading onClick={onClick}>
        Sending…
      </Button>,
    )
    const button = screen.getByRole("button", { name: "Sending…" })

    expect(button).toHaveProperty("ariaBusy", "true")
    await userEvent.click(button)
    expect(onClick).not.toHaveBeenCalled()
  })

  it("clicks normally otherwise", async () => {
    const onClick = vi.fn()

    render(<Button onClick={onClick}>Invite user</Button>)
    await userEvent.click(screen.getByRole("button", { name: "Invite user" }))
    expect(onClick).toHaveBeenCalledOnce()
  })
})

function Dashboards({ onChange }: { onChange: (value: string[]) => void }) {
  const [value, setValue] = useState(["both"])

  return (
    <ToggleGroup
      variant="segmented"
      value={value}
      onValueChange={(next) => {
        setValue(next)
        onChange(next)
      }}
      aria-label="What they can see"
    >
      <ToggleGroupItem value="analytics">Analytics</ToggleGroupItem>
      <ToggleGroupItem value="conversations">Conversations</ToggleGroupItem>
      <ToggleGroupItem value="both">Both</ToggleGroupItem>
    </ToggleGroup>
  )
}

describe("ToggleGroup segmented", () => {
  it("always keeps one option picked", async () => {
    const onChange = vi.fn()

    render(<Dashboards onChange={onChange} />)

    await userEvent.click(screen.getByRole("button", { name: "Both" }))
    expect(onChange).not.toHaveBeenCalled()
    expect(screen.getByRole("button", { name: "Both" }).getAttribute("aria-pressed")).toBe("true")

    await userEvent.click(screen.getByRole("button", { name: "Analytics" }))
    expect(onChange).toHaveBeenLastCalledWith(["analytics"])
    expect(screen.getByRole("button", { name: "Analytics" }).getAttribute("aria-pressed")).toBe(
      "true",
    )
    expect(screen.getByRole("button", { name: "Both" }).getAttribute("aria-pressed")).toBe("false")
  })
})

describe("Field", () => {
  it("marks required fields with a star screen readers skip, and optional ones in words", () => {
    render(
      <>
        <FieldLabel required>Escalation email</FieldLabel>
        <FieldLabel optional>Display name</FieldLabel>
      </>,
    )
    const star = screen.getByText("*")

    expect(star.getAttribute("aria-hidden")).toBe("true")
    expect(screen.getByText("Optional")).toBeTruthy()
  })

  it("turns the counter red only past the limit", () => {
    const { rerender } = render(<FieldCount count={160} max={160} />)

    expect(screen.getByText("160 / 160").hasAttribute("data-over")).toBe(false)
    rerender(<FieldCount count={184} max={160} />)
    expect(screen.getByText("184 / 160").hasAttribute("data-over")).toBe(true)
  })
})
