// @vitest-environment jsdom
/** "Insert detail" puts the detail in before the next key can arrive, so no typing is lost. */
import { act, fireEvent, render, screen } from "@testing-library/react"
import { expect, it, vi } from "vitest"

import type { DetailItem } from "@/entities/flow"
import { InsertMenu } from "@/pages/draft/ui/details/InsertMenu"

it("inserts within the click itself, without waiting for a timer", async () => {
  const onInsert = vi.fn<(source: string) => void>()
  const item: DetailItem = {
    path: "ctx.ticket_id",
    name: "Ticket ID",
    group: "saved",
    source: "{{ ctx.ticket_id }}",
  }

  render(<InsertMenu items={[item]} onInsert={onInsert} />)
  fireEvent.click(screen.getByTestId("insert-detail-open"))
  const choice = await screen.findByTestId("insert-detail-item")

  vi.useFakeTimers()

  try {
    // Timers stand still: only the click and its microtasks run.
    await act(async () => {
      fireEvent.click(choice)
      await Promise.resolve()
    })
    expect(onInsert).toHaveBeenCalledExactlyOnceWith("{{ ctx.ticket_id }}")
  } finally {
    vi.useRealTimers()
  }
})
